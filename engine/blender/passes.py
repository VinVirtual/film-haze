"""Write the depth (and optional sky and height) passes for a finished shot.

Run inside Blender, in the background, on the .blend file the shot came from:

    blender --background shot.blend --python-exit-code 1 --python passes.py -- --out DIR

It renders on the CPU with Cycles at a few samples, with no light bounces, depth of
field, motion blur, compositor or sequencer. It never saves the .blend file.

Output:
    DIR/depth_0001.exr ...   multilayer EXR holding Depth, and alpha (sky) and Position if asked
    DIR/camera.json          lens, focus and camera position for every frame, and the sun direction
"""
import argparse
import json
import os
import sys

import bpy
from mathutils import Vector


def parse_args(argv):
    own = argv[argv.index("--") + 1:] if "--" in argv else []
    p = argparse.ArgumentParser(prog="passes.py")
    p.add_argument("--out", required=True, help="folder for the passes (created if missing)")
    p.add_argument("--frames", help="first-last, for example 1-96 (default: the scene's range)")
    p.add_argument("--step", type=int, default=1)
    p.add_argument("--scale", type=float, default=2.0,
                   help="depth size as a multiple of the colour size (default 2)")
    p.add_argument("--samples", type=int, default=2)
    p.add_argument("--threads", type=int, default=2)
    p.add_argument("--sky", action="store_true", help="also write the sky mask")
    p.add_argument("--height", action="store_true", help="also write world positions")
    p.add_argument("--clay", action="store_true",
                   help="one plain material for everything: faster, but cut-out leaves become solid cards")
    p.add_argument("--overwrite", action="store_true", help="render frames that already exist again")
    args = p.parse_args(own)
    if args.samples < 1 or args.samples > 256:
        p.error("--samples must be 1 to 256")
    if not 0.25 <= args.scale <= 4:
        p.error("--scale must be 0.25 to 4")
    if args.threads < 1 or args.step < 1:
        p.error("--threads and --step must be 1 or more")
    return args


def frame_list(scene, text, step):
    if not text:
        return list(range(scene.frame_start, scene.frame_end + 1, step))
    first, _, last = text.partition("-")
    try:
        a, b = int(first), int(last or first)
    except ValueError:
        sys.exit(f"passes: --frames should look like 1-96, not {text!r}")
    if b < a:
        sys.exit("passes: the last frame is before the first")
    return list(range(a, b + 1, step))


def set_if(owner, name, value):
    """Set a property that some Blender versions do not have."""
    if hasattr(owner, name):
        setattr(owner, name, value)


def set_up(scene, args):
    r, c = scene.render, scene.cycles
    r.engine = "CYCLES"
    c.device = "CPU"
    c.samples = args.samples
    c.use_adaptive_sampling = False
    c.use_denoising = False
    c.seed = 0
    set_if(c, "use_animated_seed", False)      # a seed that changes makes the edges of the depth shimmer
    for name in ("max_bounces", "diffuse_bounces", "glossy_bounces", "transmission_bounces", "volume_bounces"):
        set_if(c, name, 0)
    set_if(c, "pixel_filter_type", "BOX")
    set_if(c, "filter_width", 1.0)
    r.use_motion_blur = False
    set_if(r, "use_compositing", False)
    set_if(r, "use_sequencer", False)
    set_if(r, "use_persistent_data", True)
    r.film_transparent = bool(args.sky)
    r.threads_mode = "FIXED"
    r.threads = args.threads
    r.use_overwrite = True
    r.use_border = False
    layer_settings = r.image_settings
    set_if(layer_settings, "media_type", "MULTI_LAYER_IMAGE")   # Blender 5 asks for this first
    layer_settings.file_format = "OPEN_EXR_MULTILAYER"
    layer_settings.color_depth = "32"
    layer_settings.exr_codec = "ZIP"
    colour_size = [int(r.resolution_x * r.resolution_percentage / 100),
                   int(r.resolution_y * r.resolution_percentage / 100)]
    r.resolution_x = max(1, round(colour_size[0] * args.scale))
    r.resolution_y = max(1, round(colour_size[1] * args.scale))
    r.resolution_percentage = 100
    layers = [v for v in scene.view_layers if v.use]
    for i, layer in enumerate(layers):
        layer.use = i == 0
        layer.use_pass_z = True
        layer.use_pass_position = bool(args.height)
        if args.clay:
            layer.material_override = bpy.data.materials.new("film-haze clay")
    if len(layers) > 1:
        print(f"passes: only the first of {len(layers)} view layers is used ({layers[0].name})")
    return colour_size


def sun_direction(scene, depsgraph):
    """Direction from the scene to the strongest sun light, or None."""
    best, power = None, 0.0
    for inst in depsgraph.object_instances:
        ob = inst.object
        if ob.type == "LIGHT" and ob.data.type == "SUN" and ob.data.energy > power:
            axis = inst.matrix_world.to_3x3() @ Vector((0, 0, 1))
            best, power = [round(v, 6) for v in axis.normalized()], ob.data.energy
    return best


def camera_info(scene):
    graph = bpy.context.evaluated_depsgraph_get()
    cam = scene.camera.evaluated_get(graph)
    data = cam.data
    if data.type != "PERSP":
        sys.exit(f"passes: {data.type.lower()} cameras are not supported, only perspective ones")
    m = cam.matrix_world.normalized()
    info = {
        "position": list(m.translation),
        "right": list(m.col[0][:3]), "up": list(m.col[1][:3]), "back": list(m.col[2][:3]),
    }
    corners = data.view_frame(scene=scene)     # corners of the view, lens shift included
    depth = -corners[0].z
    info["tan_x"] = (max(c.x for c in corners) - min(c.x for c in corners)) / 2 / depth
    info["tan_y"] = (max(c.y for c in corners) - min(c.y for c in corners)) / 2 / depth
    info["centre"] = [sum(c.x for c in corners) / 4 / depth, sum(c.y for c in corners) / 4 / depth]
    if data.dof.use_dof:
        focus = data.dof.focus_distance
        if data.dof.focus_object:
            target = data.dof.focus_object.evaluated_get(graph).matrix_world.translation
            focus = abs((m.inverted() @ target).z)
        info["dof"] = {"focus": focus, "fstop": data.dof.aperture_fstop, "lens_mm": data.lens,
                       "sensor_mm": data.sensor_width, "unit_scale": scene.unit_settings.scale_length or 1.0}
    return info, sun_direction(scene, graph)


def main():
    args = parse_args(sys.argv)
    scene = bpy.context.scene
    if scene.camera is None:
        sys.exit("passes: the scene has no camera")
    out = os.path.abspath(args.out)
    os.makedirs(out, exist_ok=True)
    frames = frame_list(scene, args.frames, args.step)
    colour_size = set_up(scene, args)
    meta = {"tool": "film-haze", "colour_size": colour_size,
            "depth_size": [scene.render.resolution_x, scene.render.resolution_y],
            "depth_kind": "z",
            "sky_mask": args.sky, "height": args.height, "sun": None, "frames": {}}
    for n in frames:
        scene.frame_set(n)
        info, sun = camera_info(scene)
        meta["frames"][str(n)] = info
        meta["sun"] = meta["sun"] or sun
    target = os.path.join(out, "camera.json")
    with open(target + ".part", "w", encoding="utf-8") as f:
        json.dump(meta, f, indent=1)
    os.replace(target + ".part", target)
    for n in frames:
        final = os.path.join(out, f"depth_{n:04d}.exr")
        if os.path.exists(final) and not args.overwrite:
            print(f"passes: frame {n} is already there")
            continue
        scene.frame_set(n)
        part = os.path.join(out, f"part_{n:04d}.exr")
        scene.render.filepath = part
        bpy.ops.render.render(write_still=True)
        os.replace(part, final)
        print(f"passes: frame {n} written", flush=True)
    print(f"passes: done, {len(frames)} frames in {out}")


if __name__ == "__main__":
    main()
