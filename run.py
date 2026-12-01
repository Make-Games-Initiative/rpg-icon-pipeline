#!/usr/bin/env python3
"""
RPG Icon Generation Pipeline — Top-level orchestrator.

Chains: text prompt → reference image → background removal → Trellis 2 mesh → 90s-style icon

Usage:
    python run.py --prompt "rusty iron key with bone handle" --name key
    python run.py --prompt "obsidian dagger, serpent hilt" --name dagger --views 3 --force
"""

import argparse
import os
import subprocess
import sys
import time

PIPELINE_DIR = os.path.dirname(os.path.abspath(__file__))

# Default output subdirectories (relative to pipeline dir)
DIR_GEN = "gen"
DIR_MASKED = "masked"
DIR_MESHES = "meshes"
DIR_ICONS = "icons"


def run_stage(name, cmd, cwd=None):
    """Run a pipeline stage, printing timing info."""
    print(f"\n{'='*60}")
    print(f"  STAGE: {name}")
    print(f"{'='*60}")
    t0 = time.time()
    result = subprocess.run(cmd, cwd=cwd or PIPELINE_DIR)
    elapsed = time.time() - t0
    if result.returncode != 0:
        print(f"\nFAILED: {name} (exit code {result.returncode}, {elapsed:.1f}s)")
        sys.exit(1)
    print(f"\n  [{name}] completed in {elapsed:.1f}s")
    return elapsed


def main():
    parser = argparse.ArgumentParser(
        description="End-to-end RPG icon generation pipeline",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  python run.py --prompt "rusty iron key with bone handle" --name key
  python run.py --prompt "obsidian dagger, serpent hilt" --name dagger --views 3
  python run.py --prompt "healing potion, red liquid, cork stopper" --name potion --force
        """,
    )
    parser.add_argument("--prompt", required=True, help="Subject description for image generation")
    parser.add_argument("--name", required=True, help="Asset name (used for filenames)")
    parser.add_argument("--views", type=int, default=1, choices=[1, 3],
                        help="Number of views to generate (default: 1)")
    parser.add_argument("--seed", type=int, default=None, help="Random seed for reproducibility")
    parser.add_argument("--force", action="store_true", help="Re-run all stages even if outputs exist")
    parser.add_argument("--no-style", action="store_true", help="Disable style anchors in prompt")
    parser.add_argument("--no-dither", action="store_true", help="Disable dithering in final icon")
    parser.add_argument("--tris", type=int, default=2000, help="Target triangle count for render (default: 2000)")
    parser.add_argument("--skip-to", type=int, default=1, choices=[1, 2, 3, 4],
                        help="Skip to stage N (assumes prior outputs exist)")
    # Trellis params
    parser.add_argument("--trellis-steps", type=int, default=12, help="Trellis sampling steps (default: 12)")
    parser.add_argument("--trellis-guidance", type=float, default=7.5, help="Trellis guidance (default: 7.5)")
    parser.add_argument("--trellis-resolution", choices=["512", "1024", "1536"], default="1536",
                        help="Trellis voxel resolution. Lower (1024) avoids OOM on dense "
                             "scenes (dioramas with many small objects). Default: 1536")
    parser.add_argument("--trellis-texture-size", type=int, default=4096,
                        help="Trellis texture resolution. Lower (2048) reduces VRAM. Default: 4096")
    args = parser.parse_args()

    python = os.path.join(PIPELINE_DIR, ".venv", "bin", "python")
    if not os.path.exists(python):
        python = sys.executable
        print(f"WARNING: .venv not found, using {python}", file=sys.stderr)

    name = args.name
    timings = {}
    total_t0 = time.time()

    # --- Paths ---
    if args.views == 1:
        gen_path = os.path.join(PIPELINE_DIR, DIR_GEN, f"{name}.png")
        masked_path = os.path.join(PIPELINE_DIR, DIR_MASKED, f"{name}.png")
        trellis_inputs = [masked_path]
    else:
        gen_path = os.path.join(PIPELINE_DIR, DIR_GEN, f"{name}.png")  # base path
        view_names = ["front", "three_quarter", "side"]
        gen_paths = [os.path.join(PIPELINE_DIR, DIR_GEN, f"{name}_{v}.png") for v in view_names]
        masked_paths = [os.path.join(PIPELINE_DIR, DIR_MASKED, f"{name}_{v}.png") for v in view_names]
        trellis_inputs = masked_paths

    mesh_path = os.path.join(PIPELINE_DIR, DIR_MESHES, f"{name}.glb")
    icon_path = os.path.join(PIPELINE_DIR, DIR_ICONS, f"{name}.png")

    print(f"Pipeline: '{args.prompt}' → {icon_path}")
    print(f"Views: {args.views}, Seed: {args.seed or 'random'}")

    # --- Stage 1: Generate ---
    if args.skip_to <= 1:
        if args.views == 1:
            need_gen = args.force or not os.path.exists(gen_path)
        else:
            need_gen = args.force or not all(os.path.exists(p) for p in gen_paths)

        if need_gen:
            cmd = [python, os.path.join(PIPELINE_DIR, "01_generate.py"),
                   "--prompt", args.prompt, "--out", gen_path, "--views", str(args.views)]
            if args.seed is not None:
                cmd += ["--seed", str(args.seed)]
            if args.no_style:
                cmd += ["--no-style"]
            timings["01_generate"] = run_stage("Generate Reference Image", cmd)
        else:
            print("\n[01_generate] Skipped (output exists, use --force to re-run)")

    # --- Stage 2: Background Removal ---
    if args.skip_to <= 2:
        if args.views == 1:
            inputs_to_mask = [(gen_path, masked_path)]
        else:
            inputs_to_mask = list(zip(gen_paths, masked_paths))

        stage_time = 0
        for inp, outp in inputs_to_mask:
            if args.force or not os.path.exists(outp):
                if not os.path.exists(inp):
                    print(f"ERROR: Expected input missing: {inp}", file=sys.stderr)
                    sys.exit(1)
                cmd = [python, os.path.join(PIPELINE_DIR, "02_bgremove.py"),
                       "--in", inp, "--out", outp]
                stage_time += run_stage(f"Background Remove ({os.path.basename(inp)})", cmd)
            else:
                print(f"\n[02_bgremove] Skipped {os.path.basename(outp)} (exists)")
        if stage_time > 0:
            timings["02_bgremove"] = stage_time

    # --- Stage 3: Trellis 2 Mesh ---
    if args.skip_to <= 3:
        if args.force or not os.path.exists(mesh_path):
            for inp in trellis_inputs:
                if not os.path.exists(inp):
                    print(f"ERROR: Expected input missing: {inp}", file=sys.stderr)
                    sys.exit(1)
            cmd = [python, os.path.join(PIPELINE_DIR, "03_trellis.py"),
                   "--in"] + trellis_inputs + [
                   "--out", mesh_path,
                   "--steps", str(args.trellis_steps),
                   "--guidance", str(args.trellis_guidance),
                   "--resolution", args.trellis_resolution,
                   "--texture-size", str(args.trellis_texture_size)]
            if args.seed is not None:
                cmd += ["--seed", str(args.seed)]
            timings["03_trellis"] = run_stage("Trellis 2 Mesh Generation", cmd)
        else:
            print("\n[03_trellis] Skipped (output exists, use --force to re-run)")

    # --- Stage 4: Render + Post-process ---
    if args.skip_to <= 4:
        if args.force or not os.path.exists(icon_path):
            if not os.path.exists(mesh_path):
                print(f"ERROR: Expected mesh missing: {mesh_path}", file=sys.stderr)
                sys.exit(1)
            cmd = [python, os.path.join(PIPELINE_DIR, "04_render.py"),
                   "--in", mesh_path, "--out", icon_path,
                   "--tris", str(args.tris),
                   "--color-ref", trellis_inputs[0]]
            if args.no_dither:
                cmd += ["--no-dither"]
            timings["04_render"] = run_stage("Blender Render + Icon Post-process", cmd)
        else:
            print("\n[04_render] Skipped (output exists, use --force to re-run)")

    # --- Summary ---
    total_time = time.time() - total_t0
    print(f"\n{'='*60}")
    print(f"  PIPELINE COMPLETE")
    print(f"{'='*60}")
    print(f"  Output: {icon_path}")
    for stage, elapsed in timings.items():
        print(f"  {stage}: {elapsed:.1f}s")
    print(f"  Total: {total_time:.1f}s")

    if os.path.exists(icon_path):
        from PIL import Image
        img = Image.open(icon_path)
        print(f"  Size: {img.size[0]}x{img.size[1]}, Mode: {img.mode}")


if __name__ == "__main__":
    main()
