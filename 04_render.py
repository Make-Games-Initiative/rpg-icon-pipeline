#!/usr/bin/env python3
"""
Stage 4: Render GLB to 90s-style RPG icon via headless Blender + Pillow post-process.

Usage:
    python 04_render.py --in meshes/dagger.glb --out icons/dagger.png
    python 04_render.py --in meshes/dagger.glb --out icons/dagger.png --no-dither --tris 1000
"""

import argparse
import os
import subprocess
import sys
import tempfile

BLENDER_CMD = os.environ.get("BLENDER", "blender")

# Blender Python script executed inside `blender --background --python`
BLENDER_SCRIPT = r'''
import bpy
import bmesh
import sys
import os
import math
import json

argv = sys.argv
if "--" in argv:
    our_args = argv[argv.index("--") + 1:]
else:
    our_args = []

params = json.loads(our_args[0])
glb_path = params["glb_path"]
out_path = params["out_path"]
target_tris = params["target_tris"]
elevation_deg = params["elevation"]
azimuth_deg = params["azimuth"]
render_size = params["render_size"]
samples = params["samples"]
transparent_bg = params["transparent_bg"]

# --- Clean scene ---
bpy.ops.wm.read_factory_settings(use_empty=True)

# --- Import GLB ---
bpy.ops.import_scene.gltf(filepath=glb_path)

# --- Find mesh objects ---
meshes = [obj for obj in bpy.context.scene.objects if obj.type == 'MESH']
if not meshes:
    print("ERROR: No mesh objects found in GLB", file=sys.stderr)
    sys.exit(1)

# --- Join all meshes ---
bpy.context.view_layer.objects.active = meshes[0]
for obj in meshes:
    obj.select_set(True)
if len(meshes) > 1:
    bpy.ops.object.join()

obj = bpy.context.active_object

# --- Decimate ---
bpy.ops.object.mode_set(mode='EDIT')
bm = bmesh.from_edit_mesh(obj.data)
bmesh.ops.triangulate(bm, faces=bm.faces[:])
bmesh.update_edit_mesh(obj.data)
bpy.ops.object.mode_set(mode='OBJECT')

current_tris = len(obj.data.polygons)
print(f"Current tris: {current_tris}, target: {target_tris}")

if current_tris > target_tris:
    ratio = target_tris / current_tris
    mod = obj.modifiers.new(name="Decimate", type='DECIMATE')
    mod.ratio = ratio
    mod.use_collapse_triangulate = True
    bpy.ops.object.modifier_apply(modifier=mod.name)
    final_tris = len(obj.data.polygons)
    print(f"Decimated to {final_tris} tris (ratio={ratio:.4f})")

# --- Center and normalize scale ---
bpy.ops.object.origin_set(type='ORIGIN_GEOMETRY', center='BOUNDS')
obj.location = (0, 0, 0)

dims = obj.dimensions
max_dim = max(dims)
if max_dim > 0:
    scale_factor = 1.0 / max_dim
    obj.scale = (scale_factor, scale_factor, scale_factor)
    bpy.ops.object.transform_apply(scale=True)

# --- Create an empty at origin as camera target ---
target_empty = bpy.data.objects.new("CamTarget", None)
target_empty.location = (0, 0, 0)
bpy.context.scene.collection.objects.link(target_empty)

# --- Camera setup (orthographic) ---
cam_data = bpy.data.cameras.new("Camera")
cam_data.type = 'ORTHO'
cam_data.ortho_scale = 1.6
cam_obj = bpy.data.objects.new("Camera", cam_data)
bpy.context.scene.collection.objects.link(cam_obj)
bpy.context.scene.camera = cam_obj

elev = math.radians(elevation_deg)
azim = math.radians(azimuth_deg)
dist = 3.0
cam_x = dist * math.cos(elev) * math.sin(azim)
cam_y = -dist * math.cos(elev) * math.cos(azim)
cam_z = dist * math.sin(elev)
cam_obj.location = (cam_x, cam_y, cam_z)

track = cam_obj.constraints.new(type='TRACK_TO')
track.target = target_empty
track.track_axis = 'TRACK_NEGATIVE_Z'
track.up_axis = 'UP_Y'

# --- Lighting: 3-point rig ---
# Energies are tuned for dark/saturated materials (deep violet etc.),
# which absorb a lot of light and otherwise render near-black.
key_data = bpy.data.lights.new("Key", type='SUN')
key_data.energy = 5.5
key_data.color = (1.0, 0.95, 0.9)
key_obj = bpy.data.objects.new("Key", key_data)
key_obj.rotation_euler = (math.radians(50), math.radians(10), math.radians(40))
bpy.context.scene.collection.objects.link(key_obj)

fill_data = bpy.data.lights.new("Fill", type='SUN')
fill_data.energy = 2.8
fill_data.color = (0.9, 0.93, 1.0)
fill_obj = bpy.data.objects.new("Fill", fill_data)
fill_obj.rotation_euler = (math.radians(40), math.radians(-10), math.radians(-50))
bpy.context.scene.collection.objects.link(fill_obj)

back_data = bpy.data.lights.new("Back", type='SUN')
back_data.energy = 1.8
back_data.color = (1.0, 1.0, 1.0)
back_obj = bpy.data.objects.new("Back", back_data)
back_obj.rotation_euler = (math.radians(-20), math.radians(0), math.radians(180))
bpy.context.scene.collection.objects.link(back_obj)

# --- Render settings ---
scene = bpy.context.scene
scene.render.engine = 'CYCLES'
scene.cycles.device = 'GPU'
# Enable CUDA/OPTIX
prefs = bpy.context.preferences.addons['cycles'].preferences
prefs.compute_device_type = 'CUDA'
prefs.get_devices()
for device in prefs.devices:
    device.use = True

scene.cycles.samples = samples
scene.render.resolution_x = render_size
scene.render.resolution_y = render_size
scene.render.resolution_percentage = 100
scene.render.image_settings.file_format = 'PNG'
scene.render.image_settings.color_mode = 'RGBA'
scene.render.image_settings.color_depth = '8'

# Minimal AA for pixel-art crispness
scene.cycles.pixel_filter_type = 'BOX'
scene.cycles.filter_width = 0.01

# World: always provide ambient fill so unlit faces aren't pure black.
# With film_transparent the background stays transparent in the alpha
# channel, but the world still illuminates the object.
world = bpy.data.worlds.new("World")
scene.world = world
world.use_nodes = True
bg_node = world.node_tree.nodes["Background"]

if transparent_bg:
    scene.render.film_transparent = True
    # Dim neutral ambient — lifts shadow detail on dark materials.
    bg_node.inputs[0].default_value = (0.22, 0.22, 0.24, 1.0)
    bg_node.inputs[1].default_value = 1.0
else:
    scene.render.film_transparent = False
    bg_node.inputs[0].default_value = (0.75, 0.75, 0.75, 1.0)

scene.view_layers[0].cycles.use_denoising = True

# --- Render ---
os.makedirs(os.path.dirname(out_path) or ".", exist_ok=True)
scene.render.filepath = out_path
bpy.ops.render.render(write_still=True)
print(f"BLENDER_RENDER_OK: {out_path}")
'''


def _match_histogram(src, ref):
    """Per-channel histogram match: remap src (Nx3) to ref's (Mx3) distribution.
    Returns a (256,3) uint8 LUT."""
    import numpy as np
    lut = np.zeros((256, 3), dtype=np.uint8)
    for c in range(3):
        s_hist = np.bincount(src[:, c], minlength=256).astype(float)
        r_hist = np.bincount(ref[:, c], minlength=256).astype(float)
        s_cdf = np.cumsum(s_hist) / max(s_hist.sum(), 1)
        r_cdf = np.cumsum(r_hist) / max(r_hist.sum(), 1)
        lut[:, c] = np.interp(s_cdf, r_cdf, np.arange(256)).astype(np.uint8)
    return lut


def color_grade(rgb_np, mask, ref_path, saturation, contrast):
    """Push rendered colors back toward the input concept: optional
    histogram-match to the reference mask, then saturation + contrast.
    Stats are computed over opaque pixels only so the (discarded)
    background can't skew the grade."""
    from PIL import Image
    import numpy as np

    out = rgb_np.copy()
    opaque = out[mask]

    if ref_path and os.path.exists(ref_path):
        ref_im = Image.open(ref_path).convert("RGBA")
        ref_a = np.array(ref_im)
        ref_rgb = ref_a[..., :3]
        ref_op = ref_rgb[ref_a[..., 3] > 128]
        if len(ref_op) and len(opaque):
            lut = _match_histogram(opaque.reshape(-1, 3), ref_op.reshape(-1, 3))
            out = lut[out, np.arange(3)]
            opaque = out[mask]

    # Contrast around the opaque-pixel mean.
    if len(opaque):
        m = float(opaque.mean())
        out = np.clip((out.astype(float) - m) * contrast + m, 0, 255).astype(np.uint8)

    # Saturation via HSV (PIL handles the colour conversion).
    hsv = np.array(Image.fromarray(out, "RGB").convert("HSV")).astype(float)
    hsv[..., 1] = np.clip(hsv[..., 1] * saturation, 0, 255)
    out = np.array(Image.fromarray(hsv.astype(np.uint8), "HSV").convert("RGB"))
    return out


def postprocess_icon(raw_path, final_path, dither=True, color_ref=None,
                     saturation=1.4, contrast=1.25):
    """Quantize render to 256-color indexed palette with optional dithering.
    Optionally colour-grades toward `color_ref` (the input mask) first."""
    from PIL import Image
    import numpy as np

    img = Image.open(raw_path).convert("RGBA")

    # Resize to exactly 256x256 if not already
    if img.size != (256, 256):
        img = img.resize((256, 256), Image.LANCZOS)

    # Separate alpha channel
    r, g, b, a = img.split()

    # Hard-threshold alpha to binary
    a_np = np.array(a)
    a_np = np.where(a_np > 128, 255, 0).astype(np.uint8)
    a = Image.fromarray(a_np, "L")

    # Colour-grade RGB toward the input concept before quantizing.
    rgb_np = np.array(Image.merge("RGB", (r, g, b)))
    if saturation != 1.0 or contrast != 1.0 or color_ref:
        rgb_np = color_grade(rgb_np, a_np > 128, color_ref, saturation, contrast)
        graded = "histogram-matched + " if (color_ref and os.path.exists(color_ref)) else ""
        print(f"  Colour-graded ({graded}sat x{saturation}, contrast x{contrast})")

    # Quantize RGB to indexed palette
    rgb = Image.fromarray(rgb_np, "RGB")
    dither_mode = Image.Dither.FLOYDSTEINBERG if dither else Image.Dither.NONE
    rgb_quantized = rgb.quantize(colors=255, method=Image.Quantize.MEDIANCUT, dither=dither_mode)

    # Convert back to RGBA with preserved alpha
    rgb_back = rgb_quantized.convert("RGB")
    result = Image.merge("RGBA", (*rgb_back.split(), a))

    # Final quantize to indexed with transparency
    # Create a palette image with alpha support
    # We use the quantized palette + one transparent color
    palette_img = result.convert("RGB").quantize(colors=255, method=Image.Quantize.MEDIANCUT, dither=dither_mode)

    # Set transparency index for fully transparent pixels
    os.makedirs(os.path.dirname(final_path) or ".", exist_ok=True)

    # Save as RGBA PNG (indexed with alpha via transparency)
    # Pillow's P mode with transparency
    a_np = np.array(a)
    if np.any(a_np == 0):
        # Find or add a transparent color index
        palette_data = palette_img.getpalette()
        # Map transparent pixels
        palette_np = np.array(palette_img)
        # Use index 0 for transparent
        palette_np[a_np == 0] = 0
        palette_img = Image.fromarray(palette_np, "P")
        palette_img.putpalette(palette_data)
        palette_img.save(final_path, transparency=0)
    else:
        palette_img.save(final_path)

    print(f"  Post-processed: {final_path} (256x256, indexed, dither={'on' if dither else 'off'})")


def render_raw(blender, input_path, raw_path, tris, elevation, azimuth,
               samples, render_size, transparent_bg):
    """Render one view of the GLB to raw_path. Returns True on success."""
    params = json.dumps({
        "glb_path": input_path,
        "out_path": raw_path,
        "target_tris": tris,
        "elevation": elevation,
        "azimuth": azimuth,
        "render_size": render_size,
        "samples": samples,
        "transparent_bg": transparent_bg,
    })

    with tempfile.NamedTemporaryFile(mode="w", suffix=".py", delete=False) as f:
        f.write(BLENDER_SCRIPT)
        script_path = f.name

    try:
        result = subprocess.run(
            [blender, "--background", "--python", script_path, "--", params],
            capture_output=True, text=True, timeout=300,
        )
        if "BLENDER_RENDER_OK" not in result.stdout:
            tail = lambda s: s[-2000:] if len(s) > 2000 else s
            print("Blender stdout:", tail(result.stdout), file=sys.stderr)
            print("Blender stderr:", tail(result.stderr), file=sys.stderr)
            return False
        for line in result.stdout.split("\n"):
            if "tris" in line.lower() or "decimate" in line.lower():
                print(f"  {line.strip()}")
    finally:
        os.unlink(script_path)

    return os.path.exists(raw_path)


def build_contact_sheet(az_paths, out_path):
    """Stitch labeled views into a 2x2 contact sheet PNG (not indexed)."""
    from PIL import Image, ImageDraw

    imgs = [(az, Image.open(p).convert("RGBA")) for az, p in az_paths]
    cell = imgs[0][1].size[0]
    sheet = Image.new("RGBA", (cell * 2, cell * 2), (38, 38, 44, 255))
    draw = ImageDraw.Draw(sheet)

    for i, (az, im) in enumerate(imgs):
        x, y = (i % 2) * cell, (i // 2) * cell
        sheet.paste(im, (x, y), im)
        label = f"--azimuth {az:g}"
        draw.rectangle([x + 4, y + 4, x + 8 + 9 * len(label), y + 22], fill=(0, 0, 0, 180))
        draw.text((x + 7, y + 7), label, fill=(255, 255, 255, 255))

    os.makedirs(os.path.dirname(out_path) or ".", exist_ok=True)
    sheet.save(out_path)
    print(f"  Contact sheet: {out_path} ({sheet.size[0]}x{sheet.size[1]}, 4 views)")


def main():
    parser = argparse.ArgumentParser(description="Render GLB to 90s-style RPG icon")
    parser.add_argument("--in", dest="input", required=True, help="Input GLB path")
    parser.add_argument("--out", required=True, help="Output PNG path")
    parser.add_argument("--tris", type=int, default=2000, help="Target triangle count (default: 2000)")
    parser.add_argument("--elevation", type=float, default=30.0, help="Camera elevation in degrees (default: 30)")
    parser.add_argument("--azimuth", type=float, default=45.0, help="Camera azimuth in degrees (default: 45)")
    parser.add_argument("--samples", type=int, default=64, help="Render samples (default: 64)")
    parser.add_argument("--no-dither", action="store_true", help="Disable Floyd-Steinberg dithering")
    parser.add_argument("--solid-bg", action="store_true", help="Use solid gray background instead of transparent")
    parser.add_argument("--render-size", type=int, default=256, help="Render resolution (default: 256)")
    parser.add_argument("--turntable", action="store_true",
                        help="Render 4 azimuths into a labeled 2x2 contact sheet "
                             "(to pick the best face), instead of a single icon")
    parser.add_argument("--color-ref", default=None,
                        help="Reference image (typically the input mask) to "
                             "histogram-match the icon's colours toward")
    parser.add_argument("--saturation", type=float, default=1.4,
                        help="Saturation multiplier in the colour-grade (default: 1.4)")
    parser.add_argument("--contrast", type=float, default=1.25,
                        help="Contrast multiplier in the colour-grade (default: 1.25)")
    parser.add_argument("--no-color-grade", action="store_true",
                        help="Disable the colour-grade (sat/contrast/histogram match)")
    parser.add_argument("--blender", default=None, help="Path to Blender executable")
    args = parser.parse_args()

    blender = args.blender or BLENDER_CMD
    input_path = os.path.abspath(args.input)
    output_path = os.path.abspath(args.out)

    if not os.path.exists(input_path):
        print(f"ERROR: Input GLB not found: {input_path}", file=sys.stderr)
        sys.exit(1)

    # Verify blender
    try:
        result = subprocess.run([blender, "--version"], capture_output=True, text=True, timeout=10)
        version_line = result.stdout.strip().split("\n")[0]
        print(f"Using {version_line}")
    except (FileNotFoundError, subprocess.TimeoutExpired):
        print(f"ERROR: Blender not found at '{blender}'.", file=sys.stderr)
        print("Install Blender or set BLENDER env var.", file=sys.stderr)
        sys.exit(1)

    transparent_bg = not args.solid_bg

    if args.turntable:
        # Render 4 azimuths offset from the requested one, build a contact sheet.
        azimuths = [(args.azimuth + d) % 360 for d in (0, 90, 180, 270)]
        print(f"Turntable: rendering azimuths {', '.join(f'{a:g}' for a in azimuths)}...")
        az_paths = []
        for az in azimuths:
            raw = f"{output_path}.az{az:g}.raw.png"
            if not render_raw(blender, input_path, raw, args.tris, args.elevation,
                              az, args.samples, args.render_size, transparent_bg):
                print(f"ERROR: Blender render failed at azimuth {az:g}.", file=sys.stderr)
                sys.exit(1)
            az_paths.append((az, raw))
        build_contact_sheet(az_paths, output_path)
        for _, p in az_paths:
            os.unlink(p)
        print(f"Done. Pick an angle, then re-run without --turntable using --azimuth <N>.")
        return

    # Single icon: render then post-process.
    raw_render = output_path + ".raw.png"
    print(f"Rendering {input_path}...")
    if not render_raw(blender, input_path, raw_render, args.tris, args.elevation,
                      args.azimuth, args.samples, args.render_size, transparent_bg):
        print("ERROR: Blender render failed.", file=sys.stderr)
        sys.exit(1)

    print("Post-processing to indexed palette...")
    sat = 1.0 if args.no_color_grade else args.saturation
    con = 1.0 if args.no_color_grade else args.contrast
    ref = None if args.no_color_grade else args.color_ref
    postprocess_icon(raw_render, output_path, dither=not args.no_dither,
                     color_ref=ref, saturation=sat, contrast=con)
    os.unlink(raw_render)
    print("Done.")


if __name__ == "__main__":
    import json
    main()
