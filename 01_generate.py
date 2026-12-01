#!/usr/bin/env python3
"""
Stage 1: Generate reference image(s) via ComfyUI API (Flux.1-dev or SDXL fallback).

Usage:
    python 01_generate.py --prompt "obsidian dagger, serpent hilt" --out gen/dagger.png
    python 01_generate.py --prompt "obsidian dagger" --out gen/dagger.png --views 3
"""

import argparse
import json
import os
import random
import sys
import urllib.parse
import urllib.request

try:
    import websocket
except ImportError:
    print("ERROR: websocket-client not installed. Run: uv pip install websocket-client", file=sys.stderr)
    sys.exit(1)

COMFYUI_HOST = os.environ.get("COMFYUI_HOST", "127.0.0.1:8188")

STYLE_ANCHORS = (
    "single object, centered composition, 3/4 view, neutral light-gray background, "
    "even soft studio lighting, no shadows on background, product photography style, "
    "high detail, clean edges, isolated subject"
)

VIEW_PROMPTS = {
    "front": "front view, facing camera, ",
    "three_quarter": "3/4 view, slightly angled, ",
    "side": "side view, profile, ",
}


def query_comfyui(node_class):
    """Query ComfyUI for a node's available options."""
    try:
        resp = urllib.request.urlopen(f"http://{COMFYUI_HOST}/object_info/{node_class}", timeout=5)
        info = json.loads(resp.read())
        return info.get(node_class, {}).get("input", {})
    except Exception as e:
        print(f"ERROR: Cannot reach ComfyUI at {COMFYUI_HOST}: {e}", file=sys.stderr)
        print("Make sure ComfyUI is running: python main.py --listen 127.0.0.1 --port 8188", file=sys.stderr)
        sys.exit(1)


def detect_model():
    """Detect available models and pick the best option.
    Returns (model_type, model_info_dict)."""

    # Check for Flux components (separate loaders)
    unet_info = query_comfyui("UNETLoader")
    unet_files = unet_info.get("required", {}).get("unet_name", [[]])[0]
    flux_unets = [u for u in unet_files if "flux" in u.lower() and "dev" in u.lower()]

    clip_info = query_comfyui("DualCLIPLoader")
    clip_files = clip_info.get("required", {}).get("clip_name1", [[]])[0]
    has_clip_l = any("clip_l" in c.lower() for c in clip_files)
    has_t5 = any("t5" in c.lower() for c in clip_files)

    vae_info = query_comfyui("VAELoader")
    vae_files = vae_info.get("required", {}).get("vae_name", [[]])[0]
    flux_vaes = [v for v in vae_files if "ae" in v.lower() and v.lower().endswith(".safetensors")]

    if flux_unets and has_clip_l and has_t5 and flux_vaes:
        clip_l = next(c for c in clip_files if "clip_l" in c.lower())
        t5 = next(c for c in clip_files if "t5" in c.lower())
        return "flux", {
            "unet": flux_unets[0],
            "clip_l": clip_l,
            "t5": t5,
            "vae": flux_vaes[0],
        }

    # Fallback: SDXL via CheckpointLoaderSimple
    ckpt_info = query_comfyui("CheckpointLoaderSimple")
    ckpts = ckpt_info.get("required", {}).get("ckpt_name", [[]])[0]
    sdxl = [c for c in ckpts if "sdxl" in c.lower() and "refiner" not in c.lower()]
    if sdxl:
        return "sdxl", {"checkpoint": sdxl[0]}

    if ckpts:
        print(f"WARNING: No Flux or SDXL found. Using: {ckpts[0]}", file=sys.stderr)
        return "unknown", {"checkpoint": ckpts[0]}

    print("ERROR: No usable models found in ComfyUI.", file=sys.stderr)
    print("  Flux needs: diffusion_models/flux1-dev.safetensors, clip/clip_l.safetensors,", file=sys.stderr)
    print("              clip/t5xxl_fp8_e4m3fn.safetensors, vae/ae.safetensors", file=sys.stderr)
    sys.exit(1)


def build_flux_workflow(prompt_text, model_info, seed, width=1024, height=1024):
    """Build ComfyUI workflow for Flux.1-dev (separate loaders)."""
    return {
        # Load UNET
        "10": {
            "class_type": "UNETLoader",
            "inputs": {
                "unet_name": model_info["unet"],
                "weight_dtype": "default",
            },
        },
        # Load CLIP (dual: clip_l + t5)
        "11": {
            "class_type": "DualCLIPLoader",
            "inputs": {
                "clip_name1": model_info["clip_l"],
                "clip_name2": model_info["t5"],
                "type": "flux",
            },
        },
        # Load VAE
        "12": {
            "class_type": "VAELoader",
            "inputs": {"vae_name": model_info["vae"]},
        },
        # Positive prompt
        "6": {
            "class_type": "CLIPTextEncode",
            "inputs": {
                "text": prompt_text,
                "clip": ["11", 0],
            },
        },
        # Flux guidance (built-in to model, replaces CFG)
        "13": {
            "class_type": "FluxGuidance",
            "inputs": {
                "conditioning": ["6", 0],
                "guidance": 3.5,
            },
        },
        # Empty latent
        "5": {
            "class_type": "EmptySD3LatentImage",
            "inputs": {"width": width, "height": height, "batch_size": 1},
        },
        # Sampler
        "3": {
            "class_type": "KSampler",
            "inputs": {
                "seed": seed,
                "steps": 30,
                "cfg": 1.0,
                "sampler_name": "euler",
                "scheduler": "simple",
                "denoise": 1.0,
                "model": ["10", 0],
                "positive": ["13", 0],
                "negative": ["6", 0],  # Flux ignores negative at cfg=1
                "latent_image": ["5", 0],
            },
        },
        # Decode
        "8": {
            "class_type": "VAEDecode",
            "inputs": {"samples": ["3", 0], "vae": ["12", 0]},
        },
        # Save
        "9": {
            "class_type": "SaveImage",
            "inputs": {"images": ["8", 0], "filename_prefix": "pipeline"},
        },
    }


def build_sdxl_workflow(prompt_text, checkpoint, seed, width=1024, height=1024):
    """Build ComfyUI workflow for SDXL (single checkpoint)."""
    return {
        "3": {
            "class_type": "KSampler",
            "inputs": {
                "seed": seed,
                "steps": 25,
                "cfg": 7.0,
                "sampler_name": "dpmpp_2m_sde",
                "scheduler": "karras",
                "denoise": 1.0,
                "model": ["4", 0],
                "positive": ["6", 0],
                "negative": ["7", 0],
                "latent_image": ["5", 0],
            },
        },
        "4": {
            "class_type": "CheckpointLoaderSimple",
            "inputs": {"ckpt_name": checkpoint},
        },
        "5": {
            "class_type": "EmptyLatentImage",
            "inputs": {"width": width, "height": height, "batch_size": 1},
        },
        "6": {
            "class_type": "CLIPTextEncode",
            "inputs": {"text": prompt_text, "clip": ["4", 1]},
        },
        "7": {
            "class_type": "CLIPTextEncode",
            "inputs": {
                "text": "blurry, low quality, watermark, text, multiple objects, cluttered background",
                "clip": ["4", 1],
            },
        },
        "8": {
            "class_type": "VAEDecode",
            "inputs": {"samples": ["3", 0], "vae": ["4", 2]},
        },
        "9": {
            "class_type": "SaveImage",
            "inputs": {"images": ["8", 0], "filename_prefix": "pipeline"},
        },
    }


def queue_prompt(workflow, client_id):
    """Submit a workflow to ComfyUI and return the prompt_id."""
    data = json.dumps({"prompt": workflow, "client_id": client_id}).encode()
    req = urllib.request.Request(
        f"http://{COMFYUI_HOST}/prompt",
        data=data,
        headers={"Content-Type": "application/json"},
    )
    resp = urllib.request.urlopen(req)
    result = json.loads(resp.read())
    if "error" in result:
        print(f"ERROR: ComfyUI rejected prompt: {result['error']}", file=sys.stderr)
        if "node_errors" in result:
            for nid, err in result["node_errors"].items():
                print(f"  Node {nid}: {err}", file=sys.stderr)
        sys.exit(1)
    return result["prompt_id"]


def wait_for_completion(prompt_id, client_id):
    """Wait for a prompt to complete via websocket, return output images info."""
    ws = websocket.WebSocket()
    ws.connect(f"ws://{COMFYUI_HOST}/ws?clientId={client_id}")
    try:
        while True:
            msg = ws.recv()
            if isinstance(msg, str):
                data = json.loads(msg)
                if data.get("type") == "executing":
                    ed = data["data"]
                    if ed.get("prompt_id") == prompt_id and ed.get("node") is None:
                        break
                elif data.get("type") == "execution_error":
                    ed = data["data"]
                    if ed.get("prompt_id") == prompt_id:
                        print(f"ERROR: Execution failed: {ed.get('exception_message', 'unknown')}", file=sys.stderr)
                        return []
    finally:
        ws.close()

    resp = urllib.request.urlopen(f"http://{COMFYUI_HOST}/history/{prompt_id}")
    history = json.loads(resp.read())
    outputs = history[prompt_id]["outputs"]
    images = []
    for node_id, node_out in outputs.items():
        if "images" in node_out:
            for img in node_out["images"]:
                images.append(img)
    return images


def download_image(filename, subfolder, folder_type):
    """Download an image from ComfyUI."""
    params = urllib.parse.urlencode({"filename": filename, "subfolder": subfolder, "type": folder_type})
    resp = urllib.request.urlopen(f"http://{COMFYUI_HOST}/view?{params}")
    return resp.read()


def generate_single(prompt_text, model_type, model_info, seed, out_path):
    """Generate a single image and save it."""
    client_id = f"pipeline_{random.randint(0, 0xFFFFFFFF):08x}"

    if model_type == "flux":
        workflow = build_flux_workflow(prompt_text, model_info, seed)
    else:
        workflow = build_sdxl_workflow(prompt_text, model_info["checkpoint"], seed)

    prompt_id = queue_prompt(workflow, client_id)
    print(f"  Queued prompt {prompt_id}, waiting...")
    images = wait_for_completion(prompt_id, client_id)

    if not images:
        print("ERROR: No images returned from ComfyUI.", file=sys.stderr)
        return False

    img_info = images[0]
    img_data = download_image(img_info["filename"], img_info.get("subfolder", ""), img_info["type"])

    os.makedirs(os.path.dirname(out_path) or ".", exist_ok=True)
    with open(out_path, "wb") as f:
        f.write(img_data)
    print(f"  Saved: {out_path}")
    return True


def main():
    parser = argparse.ArgumentParser(description="Generate reference image(s) via ComfyUI")
    parser.add_argument("--prompt", required=True, help="Subject description (e.g. 'obsidian dagger, serpent hilt')")
    parser.add_argument("--out", required=True, help="Output path (e.g. gen/dagger.png)")
    parser.add_argument("--views", type=int, default=1, choices=[1, 3],
                        help="Number of views: 1 (default) or 3 (front/three-quarter/side)")
    parser.add_argument("--seed", type=int, default=None, help="Random seed (default: random)")
    parser.add_argument("--no-style", action="store_true", help="Disable automatic style anchor injection")
    parser.add_argument("--host", default=None, help="ComfyUI host:port (default: 127.0.0.1:8188)")
    args = parser.parse_args()

    global COMFYUI_HOST
    if args.host:
        COMFYUI_HOST = args.host

    seed = args.seed if args.seed is not None else random.randint(0, 2**31 - 1)
    style = "" if args.no_style else STYLE_ANCHORS + ", "

    print("Checking ComfyUI...")
    model_type, model_info = detect_model()
    print(f"Using model: {model_type}")
    if model_type == "flux":
        print(f"  UNET:  {model_info['unet']}")
        print(f"  CLIP:  {model_info['clip_l']} + {model_info['t5']}")
        print(f"  VAE:   {model_info['vae']}")
    else:
        print(f"  Checkpoint: {model_info['checkpoint']}")

    if args.views == 1:
        full_prompt = f"{style}{args.prompt}"
        print(f"Generating single view (seed={seed})...")
        if not generate_single(full_prompt, model_type, model_info, seed, args.out):
            sys.exit(1)
    else:
        base, ext = os.path.splitext(args.out)
        for i, (view_name, view_prefix) in enumerate(VIEW_PROMPTS.items()):
            full_prompt = f"{style}{view_prefix}{args.prompt}"
            out_path = f"{base}_{view_name}{ext}"
            view_seed = seed + i
            print(f"Generating {view_name} view (seed={view_seed})...")
            if not generate_single(full_prompt, model_type, model_info, view_seed, out_path):
                sys.exit(1)

    print("Done.")


if __name__ == "__main__":
    main()
