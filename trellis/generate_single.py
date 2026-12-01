#!/usr/bin/env python3
"""
Single 3D Model Generator for TRELLIS.2
Generates one model from one image, then exits.

Usage:
    python generate_single.py input.png output.glb --seed 12345
"""

import os
os.environ['OPENCV_IO_ENABLE_OPENEXR'] = '1'
os.environ["PYTORCH_CUDA_ALLOC_CONF"] = "expandable_segments:True"

import argparse
import sys
import torch
import numpy as np
from PIL import Image
from pathlib import Path

from trellis2.pipelines import Trellis2ImageTo3DPipeline
import o_voxel


def generate_model(
    image_path: str,
    output_path: str,
    seed: int,
    resolution: str = "1536",
    steps: int = 12,
    ss_steps: int = None,
    shape_steps: int = None,
    tex_steps: int = None,
    guidance_strength: float = 7.5,
    texture_guidance: float = 1.0,
    decimation_target: int = 500000,
    texture_size: int = 4096,
    remesh_project: float = 0.0,
    uv_refine_iterations: int = 0,
    uv_global_iterations: int = 1,
    texture_format: str = "webp",
) -> None:
    """Generate a single 3D model from an image."""

    # Per-stage step counts fall back to the shared --steps value
    ss_steps = ss_steps if ss_steps is not None else steps
    shape_steps = shape_steps if shape_steps is not None else steps
    tex_steps = tex_steps if tex_steps is not None else steps

    # Map resolution to pipeline type
    pipeline_type = {
        "512": "512",
        "1024": "1024_cascade",
        "1536": "1536_cascade",
    }[resolution]

    print(f"Loading image: {image_path}")
    image = Image.open(image_path)
    if image.mode != 'RGBA':
        image = image.convert('RGBA')

    print("Loading TRELLIS.2 pipeline...")
    pipeline = Trellis2ImageTo3DPipeline.from_pretrained('microsoft/TRELLIS.2-4B')
    pipeline.cuda()

    print(f"Generating model (seed: {seed}, resolution: {resolution}, "
          f"steps: ss={ss_steps} shape={shape_steps} tex={tex_steps})...")
    outputs, latents = pipeline.run(
        image,
        seed=seed,
        preprocess_image=True,
        sparse_structure_sampler_params={
            "steps": ss_steps,
            "guidance_strength": guidance_strength,
            "guidance_rescale": 0.7,
            "rescale_t": 5.0,
        },
        shape_slat_sampler_params={
            "steps": shape_steps,
            "guidance_strength": guidance_strength,
            "guidance_rescale": 0.5,
            "rescale_t": 3.0,
        },
        tex_slat_sampler_params={
            "steps": tex_steps,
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

    print(f"Exporting GLB (decimation: {decimation_target}, texture: {texture_size}px)...")
    glb = o_voxel.postprocess.to_glb(
        vertices=mesh.vertices,
        faces=mesh.faces,
        attr_volume=mesh.attrs,
        coords=mesh.coords,
        attr_layout=pipeline.pbr_attr_layout,
        grid_size=res,
        aabb=[[-0.5, -0.5, -0.5], [0.5, 0.5, 0.5]],
        decimation_target=decimation_target,
        texture_size=texture_size,
        remesh=True,
        remesh_band=1,
        remesh_project=remesh_project,
        # More clustering iterations -> lower-distortion UV charts -> cleaner PBR bake
        mesh_cluster_refine_iterations=uv_refine_iterations,
        mesh_cluster_global_iterations=uv_global_iterations,
        use_tqdm=True,
    )

    # WebP re-encodes textures lossily (PIL default q=80); PNG keeps the bake lossless
    glb.export(output_path, extension_webp=(texture_format == "webp"))
    print(f"Saved: {output_path}")

    # Explicit cleanup
    del outputs, latents, mesh, glb, pipeline
    torch.cuda.empty_cache()


def main():
    parser = argparse.ArgumentParser(
        description="Generate a single 3D model from an image using TRELLIS.2"
    )
    parser.add_argument("input", type=str, help="Input image path")
    parser.add_argument("output", type=str, help="Output GLB path")
    parser.add_argument("--seed", "-s", type=int, default=None,
                        help="Random seed (default: random)")
    parser.add_argument("--resolution", "-r", type=str, default="1536",
                        choices=["512", "1024", "1536"],
                        help="Resolution (default: 1536)")
    parser.add_argument("--steps", type=int, default=12,
                        help="Sampling steps per stage (default: 12, try 20-30 for better quality)")
    parser.add_argument("--ss-steps", type=int, default=None,
                        help="Sparse structure steps (default: --steps)")
    parser.add_argument("--shape-steps", type=int, default=None,
                        help="Shape SLat steps (default: --steps)")
    parser.add_argument("--tex-steps", type=int, default=None,
                        help="Texture SLat steps (default: --steps)")
    parser.add_argument("--guidance", "-g", type=float, default=7.5,
                        help="Guidance strength for shape (default: 7.5)")
    parser.add_argument("--texture-guidance", type=float, default=1.0,
                        help="Guidance strength for texture (default: 1.0)")
    parser.add_argument("--decimation", "-d", type=int, default=500000,
                        help="Decimation target faces (default: 500000)")
    parser.add_argument("--texture-size", "-t", type=int, default=4096,
                        help="Texture resolution (default: 4096)")
    parser.add_argument("--remesh-project", type=float, default=0.0,
                        help="Remesh projection factor 0-1 (default: 0, try 0.9 for tighter fit)")
    parser.add_argument("--uv-refine-iterations", type=int, default=0,
                        help="UV chart refinement iterations (default: 0, higher = less UV distortion)")
    parser.add_argument("--uv-global-iterations", type=int, default=1,
                        help="UV chart global iterations (default: 1)")
    parser.add_argument("--texture-format", type=str, default="webp",
                        choices=["webp", "png"],
                        help="Texture encoding in the GLB (default: webp; png is lossless but larger)")

    args = parser.parse_args()

    if not os.path.exists(args.input):
        print(f"Error: Input file not found: {args.input}")
        return 1

    seed = args.seed if args.seed is not None else np.random.randint(0, np.iinfo(np.int32).max)

    try:
        generate_model(
            image_path=args.input,
            output_path=args.output,
            seed=seed,
            resolution=args.resolution,
            steps=args.steps,
            ss_steps=args.ss_steps,
            shape_steps=args.shape_steps,
            tex_steps=args.tex_steps,
            guidance_strength=args.guidance,
            texture_guidance=args.texture_guidance,
            decimation_target=args.decimation,
            texture_size=args.texture_size,
            remesh_project=args.remesh_project,
            uv_refine_iterations=args.uv_refine_iterations,
            uv_global_iterations=args.uv_global_iterations,
            texture_format=args.texture_format,
        )
        return 0
    except Exception as e:
        print(f"Error: {e}")
        import traceback
        traceback.print_exc()
        return 1


if __name__ == "__main__":
    sys.exit(main())
