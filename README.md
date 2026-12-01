# rpg-icon-pipeline

Turns a text prompt into a small 90s-style RPG inventory icon:

1. `01_generate.py`: sends the prompt to a running ComfyUI server and saves a reference image (Flux.1-dev, falling back to SDXL).
2. `02_bgremove.py`: removes the background with BiRefNet (falls back to RMBG-2.0) and writes an RGBA PNG.
3. `03_trellis.py`: runs Microsoft TRELLIS.2 in its own conda env to build a textured GLB mesh from the masked image.
4. `04_render.py`: renders the mesh in headless Blender, then decimates, grades, quantizes and dithers it into a 256x256 indexed PNG with a transparent background.

`run.py` chains the four stages and skips any stage whose output already exists.

![example icon](examples/gear.png) ![example icon](examples/key.png)

## Requirements

- Linux or WSL2 with an NVIDIA GPU (about 12 GB VRAM or more; TRELLIS.2 alone needs 10 to 14 GB)
- Python 3.10+ and [uv](https://github.com/astral-sh/uv)
- [ComfyUI](https://github.com/comfyanonymous/ComfyUI) running on `127.0.0.1:8188` with a Flux.1-dev or SDXL checkpoint
- [TRELLIS.2](https://github.com/microsoft/TRELLIS.2) checked out with its `trellis2` conda env
- Blender 4.0+ on `PATH` (or set `BLENDER`)

Model weights are not included. BiRefNet/RMBG and `microsoft/TRELLIS.2-4B` download from Hugging Face on first use. See [SETUP.md](SETUP.md) for the full install steps and environment variables (`COMFYUI_HOST`, `TRELLIS_DIR`, `TRELLIS_CONDA_ENV`, `BLENDER`).

## Install

```bash
uv sync
uv pip install torch torchvision --index-url https://download.pytorch.org/whl/cu128
uv pip install transformers
```

## Run

```bash
python run.py --prompt "rusty iron key with bone handle" --name key
# -> gen/key.png, masked/key.png, meshes/key.glb, icons/key.png
```

Each stage can also be run on its own:

```bash
python 01_generate.py --prompt "obsidian dagger" --out gen/dagger.png
python 02_bgremove.py --in gen/dagger.png --out masked/dagger.png
python 03_trellis.py --in masked/dagger.png --out meshes/dagger.glb
python 04_render.py --in meshes/dagger.glb --out icons/dagger.png
```

`batch_minis.sh`, `batch_extra.sh`, `make_chillroom.sh` and `regrade_set.sh` are example batch runs: several prompts with a shared color scheme, and a re-render of finished meshes with a softer grade. They expect the pipeline venv at `.venv`.

## TRELLIS.2 helper scripts (`trellis/`)

`trellis/generate_single.py` and `trellis/batch_generate.sh` are standalone tools for generating many candidate meshes per image. They are not used by `run.py`. They import the `trellis2` and `o_voxel` packages, so they must run from inside an upstream TRELLIS.2 checkout. Copy them into the checkout root:

```bash
cp trellis/generate_single.py trellis/batch_generate.sh /path/to/TRELLIS.2/
cd /path/to/TRELLIS.2
./batch_generate.sh /path/to/images -n 4 -q balanced
# -> /path/to/images/output/<image>/<n>_seed<seed>.glb
```

`batch_generate.sh` activates the `trellis2` conda env, runs one Python process per model (so GPU memory is released between runs), applies a per-model timeout, and offers `max`, `balanced` and `fast` quality presets. Run it with `-h` for all options.

TRELLIS.2 itself is not included; it is MIT licensed by Microsoft. The helper scripts follow the usage shown in its `example.py`.

## Third-party models and licenses

The MIT license below covers only the code in this repository. It does not cover the model weights the pipeline downloads or expects, or the images and meshes they produce. Each model has its own terms; check the model card before use:

| Stage | Model | License |
|---|---|---|
| 1 | [FLUX.1-dev](https://huggingface.co/black-forest-labs/FLUX.1-dev) | FLUX.1 [dev] Non-Commercial License |
| 1 (fallback) | [SDXL 1.0 base](https://huggingface.co/stabilityai/stable-diffusion-xl-base-1.0) | CreativeML Open RAIL++-M |
| 2 | [BiRefNet](https://huggingface.co/ZhengPeng7/BiRefNet) | see model card |
| 2 (fallback) | [RMBG-2.0](https://huggingface.co/briaai/RMBG-2.0) | CC BY-NC 4.0 (gated) |
| 3 | [microsoft/TRELLIS.2-4B](https://huggingface.co/microsoft/TRELLIS.2-4B) | see model card |

FLUX.1-dev and RMBG-2.0 are non-commercial. For commercial use, use models whose licenses allow it (for example SDXL for stage 1 and BiRefNet for stage 2), or obtain a commercial license from the model provider.

## License

MIT for the code in this repository. See [LICENSE](LICENSE) and the model section above.
