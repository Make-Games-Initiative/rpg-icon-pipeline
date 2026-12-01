# RPG Icon Pipeline — Setup Guide

## Overview

Text prompt → AI reference image → background removal → 3D mesh → 90s-style icon PNG.

## System Requirements

- WSL2 (Ubuntu) on Windows 11
- NVIDIA RTX 4090 (or any GPU with ≥12GB VRAM)
- CUDA drivers working in WSL (`nvidia-smi` must work)
- Python 3.10+
- All files under `$HOME` on ext4 (never `/mnt/c/`)

## External Dependencies

### 1. ComfyUI (Stage 1 — Image Generation)

ComfyUI must be running on `localhost:8188` inside WSL.

**Install (if not already present):**
```bash
cd ~
git clone https://github.com/comfyanonymous/ComfyUI.git
cd ComfyUI

# Create a dedicated conda env for ComfyUI
conda create -n comfyui python=3.10 -y
conda activate comfyui

# Install PyTorch + ComfyUI deps
pip install torch torchvision --index-url https://download.pytorch.org/whl/cu128
pip install -r requirements.txt

# Start:
python main.py --listen 127.0.0.1 --port 8188
```

Keep ComfyUI on `127.0.0.1`. It has no authentication and runs any workflow it receives, so `--listen 0.0.0.0` exposes it to everyone on your network. The pipeline only needs local access (`COMFYUI_HOST` defaults to `127.0.0.1:8188`).

**Required model checkpoints** (place in `~/ComfyUI/models/checkpoints/`):
- **Flux.1-dev** (preferred): Download from https://huggingface.co/black-forest-labs/FLUX.1-dev (gated; FLUX.1 [dev] Non-Commercial License, not covered by this repo's MIT license)
  - File: `flux1-dev.safetensors` → `~/ComfyUI/models/checkpoints/`
  - Also needs the CLIP/T5 text encoders in `~/ComfyUI/models/clip/`
- **SDXL** (fallback): Any SDXL 1.0 base checkpoint (e.g., `sd_xl_base_1.0.safetensors`)

The pipeline auto-detects which checkpoint is available.

### 2. Blender (Stage 4 — Rendering)

Blender 4.0+ required (5.x works). Must be on PATH inside WSL.

```bash
which blender   # should print the path to your Blender binary
```

If not on PATH, set `BLENDER` env var or use `--blender /path/to/blender`.

### 3. Trellis 2 (Stage 3 — 3D Mesh)

Expects a TRELLIS.2 checkout at `~/TRELLIS.2` (https://github.com/microsoft/TRELLIS.2) with its conda env `trellis2`.

```bash
# Verify:
conda run -n trellis2 --cwd ~/TRELLIS.2 python -c "from trellis2.pipelines import Trellis2ImageTo3DPipeline; print('OK')"
```

Model weights auto-download from `microsoft/TRELLIS.2-4B` on first run (~8GB).

Override location with env vars:
- `TRELLIS_DIR` — path to TRELLIS.2 repo
- `TRELLIS_CONDA_ENV` — conda env name

### 4. Background Removal Models (Stage 2)

Auto-downloaded on first use via HuggingFace transformers:
- **BiRefNet** (preferred): `ZhengPeng7/BiRefNet` (~1.5GB)
- **RMBG-2.0** (fallback): `briaai/RMBG-2.0` (~200MB; gated, CC BY-NC 4.0, non-commercial)

Requires `transformers` and `torch` in the pipeline venv.

## Pipeline venv Setup

```bash
cd rpg-icon-pipeline

# Install dependencies
uv sync

# Add ML deps for background removal (large download):
uv pip install torch torchvision --index-url https://download.pytorch.org/whl/cu128
uv pip install transformers
```

## Environment Variables

| Variable | Default | Description |
|----------|---------|-------------|
| `COMFYUI_HOST` | `127.0.0.1:8188` | ComfyUI API endpoint |
| `TRELLIS_DIR` | `~/TRELLIS.2` | Trellis 2 install directory |
| `TRELLIS_CONDA_ENV` | `trellis2` | Conda env for Trellis |
| `BLENDER` | `blender` | Blender executable path |

## Quick Test

```bash
cd rpg-icon-pipeline

# Run full pipeline:
python run.py --prompt "rusty iron key with bone handle" --name key

# Output: icons/key.png (256x256, indexed palette, transparent BG)
```

## Running Individual Stages

```bash
# Stage 1: Generate reference image
python 01_generate.py --prompt "obsidian dagger" --out gen/dagger.png

# Stage 2: Remove background
python 02_bgremove.py --in gen/dagger.png --out masked/dagger.png

# Stage 3: Generate 3D mesh
python 03_trellis.py --in masked/dagger.png --out meshes/dagger.glb

# Stage 4: Render to icon
python 04_render.py --in meshes/dagger.glb --out icons/dagger.png
```

## Troubleshooting

**ComfyUI not reachable:** Make sure it's running inside WSL, not on Windows host.
```bash
curl http://localhost:8188/system_stats
```

**Blender can't find GPU:** Ensure CUDA is accessible in WSL:
```bash
nvidia-smi
```

**Trellis out of VRAM:** The 4090 has 24GB which is sufficient, but if other processes
are using GPU memory, free them first. Trellis needs ~10-14GB.

**BiRefNet download fails:** Set HuggingFace token if models are gated:
```bash
huggingface-cli login
```
