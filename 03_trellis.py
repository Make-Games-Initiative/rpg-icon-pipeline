#!/usr/bin/env python3
"""
Stage 3: Generate 3D mesh via Trellis 2 (shells out to existing install).

Usage:
    python 03_trellis.py --in masked/dagger.png --out meshes/dagger.glb
    python 03_trellis.py --in masked/dagger_front.png masked/dagger_three_quarter.png --out meshes/dagger.glb
"""

import argparse
import json
import os
import subprocess
import sys
import tempfile
import urllib.request

COMFYUI_HOST = os.environ.get("COMFYUI_HOST", "127.0.0.1:8188")


def free_comfyui_vram():
    """Tell ComfyUI to unload models and free VRAM before Trellis runs.

    ComfyUI keeps the (large) generation model resident in VRAM between
    requests; Trellis needs ~10-14GB, so on a 24GB GPU they collide. This
    is a best-effort call -- if ComfyUI isn't running it's a no-op.
    """
    try:
        data = json.dumps({"unload_models": True, "free_memory": True}).encode()
        req = urllib.request.Request(
            f"http://{COMFYUI_HOST}/free",
            data=data,
            headers={"Content-Type": "application/json"},
        )
        urllib.request.urlopen(req, timeout=10)
        print(f"  Freed ComfyUI VRAM (via {COMFYUI_HOST}/free)")
    except Exception as e:
        print(f"  (ComfyUI VRAM free skipped: {e})")

TRELLIS_DIR = os.environ.get("TRELLIS_DIR", os.path.expanduser("~/TRELLIS.2"))
TRELLIS_CONDA_ENV = os.environ.get("TRELLIS_CONDA_ENV", "trellis2")

# Inline script that runs inside the trellis2 conda env
TRELLIS_RUNNER = '''
import os
os.environ['OPENCV_IO_ENABLE_OPENEXR'] = '1'
os.environ["PYTORCH_CUDA_ALLOC_CONF"] = "expandable_segments:True"

import sys
import json
import torch
import numpy as np
from PIL import Image
from trellis2.pipelines import Trellis2ImageTo3DPipeline
import o_voxel

args = json.loads(sys.argv[1])

input_paths = args["inputs"]
output_path = args["output"]
seed = args["seed"]
steps = args["steps"]
guidance = args["guidance"]
texture_guidance = args["texture_guidance"]
decimation = args["decimation"]
texture_size = args["texture_size"]
resolution = args["resolution"]

pipeline_type = {
    "512": "512",
    "1024": "1024_cascade",
    "1536": "1536_cascade",
}[resolution]

print(f"Loading {len(input_paths)} image(s)...")
images = []
for p in input_paths:
    img = Image.open(p)
    if img.mode != "RGBA":
        img = img.convert("RGBA")
    images.append(img)

print("Loading TRELLIS.2 pipeline...")
pipeline = Trellis2ImageTo3DPipeline.from_pretrained("microsoft/TRELLIS.2-4B")
pipeline.cuda()

# Use first image for single-image mode
image = images[0]

print(f"Generating mesh (seed={seed}, steps={steps}, guidance={guidance})...")
outputs, latents = pipeline.run(
    image,
    seed=seed,
    preprocess_image=True,
    sparse_structure_sampler_params={
        "steps": steps,
        "guidance_strength": guidance,
        "guidance_rescale": 0.7,
        "rescale_t": 5.0,
    },
    shape_slat_sampler_params={
        "steps": steps,
        "guidance_strength": guidance,
        "guidance_rescale": 0.5,
        "rescale_t": 3.0,
    },
    tex_slat_sampler_params={
        "steps": steps,
        "guidance_strength": texture_guidance,
        "guidance_rescale": 0.0,
        "rescale_t": 3.0,
    },
    pipeline_type=pipeline_type,
    return_latent=True,
)

mesh = outputs[0]
mesh.simplify(16777216)  # nvdiffrast limit

shape_slat, tex_slat, res = latents

print(f"Exporting GLB (decimation={decimation}, texture={texture_size}px)...")
os.makedirs(os.path.dirname(output_path) or ".", exist_ok=True)
glb = o_voxel.postprocess.to_glb(
    vertices=mesh.vertices,
    faces=mesh.faces,
    attr_volume=mesh.attrs,
    coords=mesh.coords,
    attr_layout=pipeline.pbr_attr_layout,
    grid_size=res,
    aabb=[[-0.5, -0.5, -0.5], [0.5, 0.5, 0.5]],
    decimation_target=decimation,
    texture_size=texture_size,
    remesh=True,
    remesh_band=1,
    remesh_project=0.0,
    use_tqdm=True,
)
glb.export(output_path, extension_webp=True)
print(f"Saved: {output_path}")

del outputs, latents, mesh, glb, pipeline
torch.cuda.empty_cache()
'''


def find_conda():
    """Find conda executable."""
    for candidate in ["conda", os.path.expanduser("~/anaconda3/bin/conda"),
                      os.path.expanduser("~/miniconda3/bin/conda")]:
        try:
            subprocess.run([candidate, "--version"], capture_output=True, check=True)
            return candidate
        except (FileNotFoundError, subprocess.CalledProcessError):
            continue
    return None


def main():
    parser = argparse.ArgumentParser(description="Generate 3D mesh via Trellis 2")
    parser.add_argument("--in", dest="inputs", nargs="+", required=True,
                        help="Input RGBA image path(s)")
    parser.add_argument("--out", required=True, help="Output GLB path")
    parser.add_argument("--seed", type=int, default=42, help="Random seed (default: 42)")
    parser.add_argument("--steps", type=int, default=12,
                        help="Sampling steps per stage (default: 12)")
    parser.add_argument("--guidance", type=float, default=7.5,
                        help="Shape guidance strength (default: 7.5)")
    parser.add_argument("--texture-guidance", type=float, default=1.0,
                        help="Texture guidance strength (default: 1.0)")
    parser.add_argument("--decimation", type=int, default=500000,
                        help="Decimation target faces (default: 500000)")
    parser.add_argument("--texture-size", type=int, default=4096,
                        help="Texture resolution (default: 4096)")
    parser.add_argument("--resolution", choices=["512", "1024", "1536"], default="1536",
                        help="Pipeline resolution (default: 1536)")
    parser.add_argument("--trellis-dir", default=None, help=f"Trellis install dir (default: {TRELLIS_DIR})")
    parser.add_argument("--conda-env", default=None, help=f"Conda env name (default: {TRELLIS_CONDA_ENV})")
    args = parser.parse_args()

    trellis_dir = args.trellis_dir or TRELLIS_DIR
    conda_env = args.conda_env or TRELLIS_CONDA_ENV

    if not os.path.isdir(trellis_dir):
        print(f"ERROR: Trellis directory not found: {trellis_dir}", file=sys.stderr)
        print("Set TRELLIS_DIR env var or use --trellis-dir", file=sys.stderr)
        sys.exit(1)

    for inp in args.inputs:
        if not os.path.exists(inp):
            print(f"ERROR: Input file not found: {inp}", file=sys.stderr)
            sys.exit(1)

    conda = find_conda()
    if conda is None:
        print("ERROR: conda not found.", file=sys.stderr)
        sys.exit(1)

    # Convert relative paths to absolute for the subprocess
    abs_inputs = [os.path.abspath(p) for p in args.inputs]
    abs_output = os.path.abspath(args.out)

    run_args = {
        "inputs": abs_inputs,
        "output": abs_output,
        "seed": args.seed,
        "steps": args.steps,
        "guidance": args.guidance,
        "texture_guidance": args.texture_guidance,
        "decimation": args.decimation,
        "texture_size": args.texture_size,
        "resolution": args.resolution,
    }

    args_json = json.dumps(run_args)

    print(f"Running Trellis 2 from {trellis_dir} (env: {conda_env})...")
    print(f"  Input(s): {', '.join(abs_inputs)}")
    print(f"  Output:   {abs_output}")

    free_comfyui_vram()

    result = subprocess.run(
        [conda, "run", "-n", conda_env, "--cwd", trellis_dir,
         "python", "-c", TRELLIS_RUNNER, args_json],
        cwd=trellis_dir,
    )

    if result.returncode != 0:
        print("ERROR: Trellis 2 generation failed.", file=sys.stderr)
        sys.exit(1)

    print("Done.")


if __name__ == "__main__":
    import json
    main()
