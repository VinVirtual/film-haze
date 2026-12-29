"""The command line."""
import argparse
import json
import os
import shutil
import subprocess
import sys

from . import frames, haze, look as looks, shot

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def finite(text):
    v = float(text)
    if v != v or v in (float("inf"), float("-inf")):
        raise argparse.ArgumentTypeError("must be a real number")
    return v


def add_shot_options(p):
    p.add_argument("colour", help="folder of finished frames, or one frame (PNG, JPEG, TIFF or EXR)")
    p.add_argument("depth", help="folder of depth frames, or one file (EXR, .npy or 16-bit PNG)")
    p.add_argument("--look", default="morning-mist", help="a named look, or the path of a look file")
    p.add_argument("--set", action="append", metavar="SECTION.SETTING=VALUE", help="change one setting of the look")
    p.add_argument("--camera", help="camera.json (default: the one beside the depth frames)")
    p.add_argument("--fov", type=finite, default=45, help="without camera.json: horizontal field of view in degrees")
    p.add_argument("--camera-height", type=finite, default=2, help="without camera.json: metres above the ground")
    p.add_argument("--pitch", type=finite, default=0, help="without camera.json: degrees the camera looks up")
    p.add_argument("--depth-kind", choices=("z", "distance"),
                   help="z: along the view axis (Blender). distance: along the ray")
    p.add_argument("--depth-scale", type=finite, default=1, help="metres in one depth unit")
    p.add_argument("--depth-range", type=finite, nargs=2, metavar=("NEAR", "FAR"), help="for PNG depth: black and white")


def make_job(a):
    if not 1 <= a.fov <= 170 or not -80 <= a.pitch <= 80 or a.depth_scale <= 0:
        raise shot.ShotError("--fov should be 1 to 170, --pitch -80 to 80 and --depth-scale above 0")
    camera = shot.load_camera(a.camera, a.depth)
    return {"camera": camera, "lens": {"fov": a.fov, "camera_height": a.camera_height, "pitch": a.pitch},
            "depth_kind": a.depth_kind or (camera or {}).get("depth_kind", "z"), "depth_scale": a.depth_scale,
            "depth_range": a.depth_range, "bits": getattr(a, "bits", 8)}


def make_pairs(a):
    colour = frames.listing(a.colour, frames.COLOUR_TYPES)
    if getattr(a, "frames", None):
        first, _, last = a.frames.partition("-")
        if not first.isdigit() or not (last or first).isdigit():
            raise shot.ShotError("--frames should look like 1-96")
        colour = {n: p for n, p in colour.items() if int(first) <= n <= int(last or first)}
        if not colour:
            raise shot.ShotError(f"no frames in {a.frames}")
    return frames.pair(colour, a.depth)


def cmd_looks(a):
    if a.name:
        print(json.dumps(looks.load(a.name), indent=2))
        return
    for name in looks.named_looks():
        with open(os.path.join(looks.LOOKS_DIR, name + ".json"), encoding="utf-8") as f:
            print(f"{name:16} {json.load(f).get('about', '')}")


def cmd_lint(a):
    looks.load(a.look)
    print(f"{a.look}: fine")


def cmd_inspect(a):
    look = looks.with_changes(looks.load(a.look), a.set)
    job, pairs = make_job(a), make_pairs(a)
    s = shot.settle(job, look, pairs)
    print(f"{len(pairs)} frames, camera.json {'found' if job['camera'] else 'not found: using a level camera'}")
    print(f"scene depth  {s['scene_depth']:.4g} (98 percent of what is solid is nearer than this)")
    print(f"visibility   {s['visibility']:.4g}")
    print(f"height       base {s['base']:.4g}, falloff {s['falloff']:.4g}")
    print("haze colour  " + " ".join(f"{v:.3f}" for v in s["colour"]) + f" linear, from the {s['colour_from']}")
    print("light        " + (" ".join(f"{v:.2f}" for v in s["light"]) if s["light"] else "none known"))
    for part in (0.05, 0.25, 0.5, 1.0):
        d = part * s["scene_depth"]
        v = 1 - 2.718281828 ** (-haze.CONTRAST_LIMIT * look["haze"]["strength"] * max(0, d - look["haze"]["start"]) / s["visibility"])
        print(f"  at {d:8.4g}: {min(v, look['haze']['limit']):5.0%} haze in even air")


def cmd_run(a):
    if a.memory < 256 or (a.workers is not None and a.workers < 1):
        raise shot.ShotError("--memory should be 256 MB or more and --workers 1 or more")
    look = looks.with_changes(looks.load(a.look), a.set)
    r = shot.run(make_job(a), look, make_pairs(a), a.out, a.memory, a.workers, a.force)
    print(f"done: {r['done']} new, {r['kept']} kept, in {a.out}"
          + (f". Largest worker {r['peak_mb']:.0f} MB" if r["done"] else ""))


def guard_file(path, sources, kinds):
    if os.path.splitext(path)[1].lower() not in kinds:
        raise shot.ShotError(f"--out should end in {' or '.join(kinds)}")
    if os.path.realpath(path) in {os.path.realpath(s) for s in sources}:
        raise shot.ShotError("the output is one of the source files")
    folder = os.path.dirname(os.path.abspath(path))
    os.makedirs(folder, exist_ok=True)


def both(a):
    before, after = (frames.listing(p, frames.COLOUR_TYPES) for p in (a.before, a.after))
    if len(before) == len(after) == 1:
        after = dict(zip(before, after.values()))
    same = [n for n in after if n in before]
    if not same:
        raise shot.ShotError("the two folders share no frame numbers")
    return before, after, same


def cmd_compare(a):
    from . import pictures
    before, after, same = both(a)
    guard_file(a.out, [*before.values(), *after.values()], (".mp4", ".png", ".jpg"))
    if a.out.lower().endswith(".mp4"):
        size = pictures.as_picture(after[same[0]]).size
        order = same * a.loops
        made = (pictures.split_picture(pictures.as_picture(before[n], size), pictures.as_picture(after[n], size),
                                       pictures.wipe_at(i, len(order)) if a.at is None else a.at)
                for i, n in enumerate(order))
        pictures.write_video(made, size, a.out, a.fps, a.quality)
    else:
        n = a.frame if a.frame is not None else same[len(same) // 2]
        if n not in same:
            raise shot.ShotError(f"no frame {n} in both folders")
        x, y = pictures.as_picture(before[n]), pictures.as_picture(after[n])
        x = x.resize(y.size) if x.size != y.size else x
        if a.crop:
            made = pictures.pair_crops(x, y, a.crop, a.zoom)
        else:
            made = pictures.stacked_picture(x, y) if a.stacked else pictures.split_picture(x, y, 0.5 if a.at is None else a.at)
        made.save(a.out, **({"quality": 92} if a.out.lower().endswith(".jpg") else {}))
    print(a.out)


def cmd_sheet(a):
    from . import pictures
    paths = frames.listing(a.frames_dir, frames.COLOUR_TYPES)
    guard_file(a.out, paths.values(), (".png", ".jpg"))
    pictures.contact_sheet(paths, a.columns, a.width).save(a.out)
    print(a.out)


def cmd_video(a):
    from . import pictures
    paths = frames.listing(a.frames_dir, frames.COLOUR_TYPES)
    guard_file(a.out, paths.values(), (".mp4",))
    size = pictures.as_picture(next(iter(paths.values()))).size
    n = pictures.write_video((pictures.as_picture(p, size) for p in paths.values()), size, a.out, a.fps, a.quality, a.ten_bit)
    print(f"{a.out}: {n} frames")


def find_blender():
    return os.environ.get("BLENDER") or shutil.which("blender")


def cmd_passes(a):
    blender = find_blender()
    if not blender:
        raise shot.ShotError("Blender was not found. Install it, or set BLENDER to its path")
    if not os.path.isfile(a.blend):
        raise shot.ShotError(f"no such file: {a.blend}")
    script = os.path.join(ROOT, "engine", "blender", "passes.py")
    # -Y: scripts stored inside the .blend file do not run
    cmd = [blender, "--background", "-Y", os.path.abspath(a.blend), "--python-exit-code", "1", "--python", script, "--",
           "--out", os.path.abspath(a.out), *a.rest]
    if subprocess.run(cmd).returncode:
        raise shot.ShotError("Blender stopped with an error, see above")


def cmd_test(_):
    sys.exit(subprocess.run([sys.executable, "-m", "pytest", "-q", os.path.join(ROOT, "tests")], cwd=ROOT).returncode)


def box(text):
    try:
        v = [int(x) for x in text.split(",")]
    except ValueError:
        v = []
    if len(v) != 4 or min(v) < 0 or v[2] < 1 or v[3] < 1:
        raise argparse.ArgumentTypeError("a crop is x,y,width,height")
    return v


def whole(low, high):
    def check(text):
        v = int(text)
        if not low <= v <= high:
            raise argparse.ArgumentTypeError(f"should be {low} to {high}")
        return v
    return check


def build_parser():
    p = argparse.ArgumentParser(prog="film-haze", description="Distance haze and a film finish for finished renders.")
    sub = p.add_subparsers(dest="command", required=True)

    c = sub.add_parser("passes", help="render the depth passes with Blender (CPU)")
    c.add_argument("blend")
    c.add_argument("out")
    c.add_argument("rest", nargs=argparse.REMAINDER, help="more options for engine/blender/passes.py, such as --sky")
    c.set_defaults(run=cmd_passes)

    c = sub.add_parser("inspect", help="print what the automatic values come out as, and how much haze falls where")
    add_shot_options(c)
    c.set_defaults(run=cmd_inspect)

    c = sub.add_parser("run", help="treat the frames")
    add_shot_options(c)
    c.add_argument("--out", required=True, help="folder for the finished frames")
    c.add_argument("--frames", help="only these, for example 1-24")
    c.add_argument("--memory", type=finite, default=4000, help="limit for all workers together, in MB (default 4000)")
    c.add_argument("--workers", type=int, help="most frames at a time (default: as the limit and the cores allow)")
    c.add_argument("--bits", type=int, choices=(8, 16), default=8)
    c.add_argument("--force", action="store_true", help="redo finished frames")
    c.set_defaults(run=cmd_run)

    c = sub.add_parser("compare", help="before and after: an MP4 with a moving line, or a still")
    c.add_argument("before")
    c.add_argument("after")
    c.add_argument("--out", required=True, help=".mp4, .png or .jpg")
    c.add_argument("--at", type=finite, help="fix the line here, 0 to 1")
    c.add_argument("--frame", type=int)
    c.add_argument("--stacked", action="store_true", help="two whole pictures")
    c.add_argument("--crop", type=box, action="append", metavar="X,Y,W,H", help="enlarged crops side by side")
    c.add_argument("--zoom", type=whole(1, 16), default=3)
    c.add_argument("--fps", type=whole(1, 120), default=24)
    c.add_argument("--loops", type=whole(1, 20), default=1)
    c.add_argument("--quality", type=whole(0, 40), default=17, help="x264 CRF, lower is better")
    c.set_defaults(run=cmd_compare)

    c = sub.add_parser("sheet", help="contact sheet of a folder of frames")
    c.add_argument("frames_dir")
    c.add_argument("--out", required=True)
    c.add_argument("--columns", type=whole(1, 12), default=4)
    c.add_argument("--width", type=whole(200, 8000), default=1600)
    c.set_defaults(run=cmd_sheet)

    c = sub.add_parser("video", help="encode a folder of frames")
    c.add_argument("frames_dir")
    c.add_argument("--out", required=True)
    c.add_argument("--fps", type=whole(1, 120), default=24)
    c.add_argument("--quality", type=whole(0, 40), default=17)
    c.add_argument("--ten-bit", action="store_true", help="smoother skies, but some players cannot show it")
    c.set_defaults(run=cmd_video)

    c = sub.add_parser("looks", help="list the named looks, or print one in full")
    c.add_argument("name", nargs="?")
    c.set_defaults(run=cmd_looks)
    c = sub.add_parser("lint", help="check a look file")
    c.add_argument("look")
    c.set_defaults(run=cmd_lint)
    c = sub.add_parser("test", help="run the tests")
    c.set_defaults(run=cmd_test)
    return p


def main(argv=None):
    a = build_parser().parse_args(argv)
    try:
        a.run(a)
    except (looks.LookError, shot.ShotError, frames.FrameError, OSError) as e:
        print(f"film-haze: {e}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("film-haze: stopped. Finished frames are kept, run the same command to carry on", file=sys.stderr)
        return 130
    return 0
