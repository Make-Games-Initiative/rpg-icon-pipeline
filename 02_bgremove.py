#!/usr/bin/env python3
"""
Stage 2: Remove background from generated image using BiRefNet or RMBG-2.0.

Usage:
    python 02_bgremove.py --in gen/dagger.png --out masked/dagger.png
"""

import argparse
import os
import subprocess
import sys

# This script shells out to a one-shot Python command using the pipeline venv
# since BiRefNet / transformers are heavy and we keep them in this env.

BIREFNET_SCRIPT = '''
import sys, os
os.environ["TRANSFORMERS_VERBOSITY"] = "error"

input_path = sys.argv[1]
output_path = sys.argv[2]
threshold = float(sys.argv[3])

from PIL import Image
import numpy as np
import torch
from transformers import AutoModelForImageSegmentation
from torchvision import transforms

# BiRefNet and RMBG-2.0 share the same architecture and are loaded the same
# way: AutoModelForImageSegmentation + manual preprocessing. The transformers
# pipeline("image-segmentation") API does NOT support these custom models.
device = "cuda" if torch.cuda.is_available() else "cpu"

model = None
model_name = None
for repo in ("ZhengPeng7/BiRefNet", "briaai/RMBG-2.0"):
    try:
        model = AutoModelForImageSegmentation.from_pretrained(repo, trust_remote_code=True)
        model_name = repo.split("/")[-1]
        break
    except Exception as e:
        print(f"{repo} failed ({e}), trying next...", file=sys.stderr)

if model is None:
    print("ERROR: Neither BiRefNet nor RMBG-2.0 could be loaded.", file=sys.stderr)
    sys.exit(1)

print(f"Using {model_name} for background removal (device={device})")

try:
    torch.set_float32_matmul_precision("high")
except Exception:
    pass
model.to(device)
model.float()  # weights ship as fp16; match the fp32 input tensor
model.eval()

image = Image.open(input_path).convert("RGB")
orig_size = image.size

# Standard BiRefNet/RMBG-2.0 preprocessing
image_size = (1024, 1024)
transform_image = transforms.Compose([
    transforms.Resize(image_size),
    transforms.ToTensor(),
    transforms.Normalize([0.485, 0.456, 0.406], [0.229, 0.224, 0.225]),
])

input_tensor = transform_image(image).unsqueeze(0).to(device)

with torch.no_grad():
    preds = model(input_tensor)[-1].sigmoid().cpu()

pred = preds[0].squeeze()
mask = transforms.ToPILImage()(pred)
mask = mask.convert("L").resize(orig_size, Image.LANCZOS)

# Hard alpha matte: threshold to binary
mask_np = np.array(mask)
mask_np = np.where(mask_np > int(threshold * 255), 255, 0).astype(np.uint8)
mask = Image.fromarray(mask_np, "L")

# Compose RGBA
rgba = image.convert("RGBA")
rgba.putalpha(mask)

os.makedirs(os.path.dirname(output_path) or ".", exist_ok=True)
rgba.save(output_path)
print(f"Saved: {output_path} ({rgba.size[0]}x{rgba.size[1]})")
'''


def check_dependencies():
    """Check if transformers and torch are available in the current env."""
    try:
        import importlib
        importlib.import_module("transformers")
        importlib.import_module("torch")
        return True
    except ImportError:
        return False


def main():
    parser = argparse.ArgumentParser(description="Remove background from image")
    parser.add_argument("--in", dest="input", required=True, help="Input image path")
    parser.add_argument("--out", required=True, help="Output RGBA PNG path")
    parser.add_argument("--threshold", type=float, default=0.5,
                        help="Alpha threshold for hard matte (0.0-1.0, default: 0.5)")
    parser.add_argument("--python", default=None,
                        help="Python interpreter to use (default: auto-detect)")
    args = parser.parse_args()

    if not os.path.exists(args.input):
        print(f"ERROR: Input file not found: {args.input}", file=sys.stderr)
        sys.exit(1)

    # Determine which python to use
    python_cmd = args.python
    if python_cmd is None:
        # Try current env first
        if check_dependencies():
            python_cmd = sys.executable
        else:
            # Try the pipeline venv
            venv_python = os.path.join(os.path.dirname(__file__), ".venv", "bin", "python")
            if os.path.exists(venv_python):
                python_cmd = venv_python
            else:
                python_cmd = sys.executable

    print(f"Running background removal...")
    print(f"  Input:  {args.input}")
    print(f"  Output: {args.out}")

    result = subprocess.run(
        [python_cmd, "-c", BIREFNET_SCRIPT, args.input, args.out, str(args.threshold)],
        capture_output=False,
    )

    if result.returncode != 0:
        print("ERROR: Background removal failed.", file=sys.stderr)
        print("Make sure transformers and torch are installed:", file=sys.stderr)
        print("  uv pip install transformers torch torchvision", file=sys.stderr)
        sys.exit(1)

    print("Done.")


if __name__ == "__main__":
    main()
