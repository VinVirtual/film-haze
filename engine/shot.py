"""One shot from start to end: settle the automatic values, then treat every frame."""
import hashlib
import json
import math
import os
import time
from concurrent.futures import ProcessPoolExecutor, as_completed
from concurrent.futures.process import BrokenProcessPool

import numpy as np

from . import edges, finish, frames, haze, images, look as looks

VERSION = 1                                   # raise when the maths changes, so old frames are redone
STATE = ".film-haze"
BASE_MB, BYTES_PER_PIXEL, BYTES_PER_DEPTH = 80, 160, 85       # measured, see references/how-it-works.md
MAIN_MB = 150                                 # kept free for the process that hands out the work
SAMPLED = 8                                   # frames looked at to settle "auto" values


class ShotError(ValueError):
    """The job cannot start or go on, with the reason in plain words."""


# ---------------------------------------------------------------- camera
def load_camera(path, depth_folder):
    """camera.json from the passes, or None."""
    if path is None:
        beside = os.path.join(depth_folder if os.path.isdir(depth_folder) else os.path.dirname(depth_folder), "camera.json")
        if not os.path.isfile(beside):
            return None
        path = beside
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        good = {}
        for n, cam in data["frames"].items():
            for key in ("position", "right", "up", "back"):
                if len(cam[key]) != 3 or not all(math.isfinite(float(v)) for v in cam[key]):
                    raise ValueError(f"frame {n}: bad {key}")
            if not (cam["tan_x"] > 0 and cam["tan_y"] > 0 and len(cam["centre"]) == 2):
                raise ValueError(f"frame {n}: bad lens")
            good[int(n)] = cam
        if not good:
            raise ValueError("no frames")
        return {"frames": good, "sun": data.get("sun"), "depth_kind": data.get("depth_kind", "z")}
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as e:
        raise ShotError(f"{path} is not a camera file film-haze can use: {e}") from None


def camera_for(job, n, width, height):
    cams = job["camera"]
    if cams is None:
        return haze.default_camera(width, height, **job["lens"])
    if n in cams["frames"]:
        return cams["frames"][n]
    if len(cams["frames"]) == 1:
        return next(iter(cams["frames"].values()))
    raise ShotError(f"camera.json has no frame {n}")


# ---------------------------------------------------------------- one frame
def measure(job, n, depth_path):
    """Distance, height and sky of one frame at depth size."""
    d = frames.read_depth(depth_path, job["depth_scale"], job["depth_range"])
    h, w = d.depth.shape
    cam = camera_for(job, n, w, h)
    dirs, length = haze.rays(cam, w, h)
    return d, cam, dirs, length


def treat(code, kind, depth, cam, look, fixed, frame, depth_kind="z", bits=8, dither=True):
    """The whole recipe for one frame, from pixels to pixels. No files, no shared state."""
    if looks.is_nothing(look):
        return finish.quantise(images.to_srgb(code) if kind == "linear" else code, frame, bits=bits, dither=False)
    if kind == "linear":
        c = code
    else:
        c = images.to_linear(finish.deband(code, look["clean"]["deband"]) if kind == "code8" else code)
    if look["haze"]["strength"] > 0:
        c = add_haze(c, depth, cam, look, fixed, depth_kind)
    return finish.quantise(finish.finish(c, look, frame), frame, look["grain"]["seed"], bits, dither)


def add_haze(c, depth, cam, look, fixed, depth_kind="z"):
    h, w = c.shape[:2]
    dh, dw = depth.depth.shape
    if abs(math.log((dw / dh) / (w / h))) > 0.02:
        raise ShotError(f"colour is {w}x{h} but depth is {dw}x{dh}: the shapes differ, so they are not the same view")
    dirs, length = haze.rays(cam, dw, dh)
    v = haze.veil(depth.depth, depth.sky, dirs, length, cam["position"][2], look, fixed, depth_kind, depth.world_z)
    if (dw, dh) != (w, h):
        dirs, length = haze.rays(cam, w, h)
    mean, low, high = edges.fit(v, (w, h))
    del v
    soft = None
    if cam.get("dof") and look["edges"]["blur"] > 0:
        z = np.where(haze.sky_mask(depth.depth), haze.SKY_DISTANCE, depth.depth)
        mean, soft = edges.spread_blurred(mean, edges.fit(z, (w, h))[1], cam["dof"], look["edges"]["blur"])
    air = haze.haze_colour(dirs, look, fixed)
    coarse = max(1.0, w / dw)                                 # small depth frames need a wider search
    radius = look["edges"]["radius"] and min(8, round(look["edges"]["radius"] + coarse - 1))
    return edges.apply(c, mean, low, high, air, haze.channel_powers(look), radius, soft,
                       max(1, int(min(dw / w, dh / h) + 1e-6)))


# ---------------------------------------------------------------- automatic values
def settle(job, look, pairs):
    """Work out every "auto" once for the whole shot. Doing it per frame would flicker."""
    picks = [pairs[i] for i in sorted({round(k * (len(pairs) - 1) / max(1, SAMPLED - 1)) for k in range(SAMPLED)})]
    far, low, skies, first_cam = [], [], [], None
    for n, colour_path, depth_path in picks:
        d, cam, dirs, length = measure(job, n, depth_path)
        first_cam = first_cam or cam
        nothing = haze.sky_mask(d.depth)
        solid = ~nothing
        distance = d.depth * (length if job["depth_kind"] == "z" else 1)
        if solid.any():
            far.append(float(np.percentile(distance[solid], 98)))
            z = d.world_z if d.world_z is not None else cam["position"][2] + dirs[..., 2] * distance
            low.append(float(np.percentile(z[solid], 5)))
        if nothing.mean() > 0.002 and look["haze"]["colour"] == "auto":
            code, kind = frames.read_colour(colour_path)
            c = code if kind == "linear" else images.to_linear(code)
            small = images.resize(nothing.astype(np.float32), (c.shape[1], c.shape[0])) > 0.99
            if small.any():
                up = haze.rays(cam, c.shape[1], c.shape[0])[0][..., 2]
                skies.append(np.median(c[small & (up <= np.percentile(up[small], 20))], axis=0))
    h = look["haze"]
    if not far and h["visibility"] == "auto":
        raise ShotError("the depth frames hold nothing but sky, so there is nothing to put haze on")
    depth_of_scene = float(np.median(far)) if far else 1000.0
    visibility = h["visibility"] if h["visibility"] != "auto" else max(depth_of_scene * h["reach"], 0.1)
    if h["colour"] != "auto":
        colour, source = images.to_linear(h["colour"]), "look"
    elif skies:
        colour, source = np.median(np.stack(skies), axis=0), "sky"
    else:
        colour, source = images.to_linear(h["colour_fallback"]), "fallback"
    air, light = look["height"], look["light"]
    toward = light["direction"] if light["direction"] != "auto" else (job["camera"] or {}).get("sun")
    return {
        "visibility": float(visibility), "scene_depth": depth_of_scene,
        "falloff": float(air["falloff"] if air["falloff"] != "auto" else 0.1 * visibility),
        "base": float(air["base"] if air["base"] != "auto" else (np.median(low) if low else 0)),
        "colour": [float(v) for v in colour], "colour_from": source,
        "light": None if toward is None else [float(v) for v in toward],
    }


# ---------------------------------------------------------------- the whole shot
def frame_memory_mb(pixels, depth_pixels):
    return BASE_MB + (pixels * BYTES_PER_PIXEL + depth_pixels * BYTES_PER_DEPTH) / 1e6


def worker_count(limit_mb, one_mb, cores, wanted=None):
    """As many workers as fit in the memory limit. At least one, or an error."""
    fit = int((limit_mb - MAIN_MB) // one_mb)
    if fit < 1:
        raise ShotError(f"one frame needs about {one_mb + MAIN_MB:.0f} MB, the limit is {limit_mb:.0f} MB. Raise --memory")
    return max(1, min(fit, wanted or cores))


def _stamp(path):
    s = os.stat(path)
    return [os.path.basename(path), s.st_size, s.st_mtime_ns]


def key_for(job, look, fixed, n, colour_path, depth_path):
    """Changes whenever anything that could change the finished frame does."""
    cam = (job["camera"] or {}).get("frames", {}).get(n)
    text = json.dumps([VERSION, look, fixed, n, _stamp(colour_path), _stamp(depth_path), cam, job["lens"],
                       job["depth_kind"], job["depth_scale"], job["depth_range"], job["bits"]], sort_keys=True)
    return hashlib.sha256(text.encode()).hexdigest()


def out_name(colour_path):
    return os.path.splitext(os.path.basename(colour_path))[0] + ".png"


def guard_output(out, pairs):
    """Refuse any output place that could touch a source file."""
    real = os.path.realpath(out)
    sources = {os.path.realpath(p) for _, c, d in pairs for p in (c, d)}
    if real in {os.path.dirname(s) for s in sources}:
        raise ShotError("the output folder holds the source frames. Choose another one: sources are never overwritten")
    if os.path.exists(out) and not os.path.isdir(out):
        raise ShotError(f"{out} is a file, not a folder")
    names = [out_name(c) for _, c, _ in pairs]
    if len(set(names)) != len(names):
        raise ShotError("two colour frames would get the same output name")
    for name in names:
        target = os.path.join(out, name)
        if os.path.islink(target):
            raise ShotError(f"{target} is a link. Remove it first: writing through links could change a source")


def _work(task):
    job, look, fixed, n, colour_path, depth_path, target, key_path, key = task
    began = time.time()
    code, kind = frames.read_colour(colour_path)
    h, w = code.shape[:2]
    depth = frames.read_depth(depth_path, job["depth_scale"], job["depth_range"])
    cam = camera_for(job, n, w, h)
    pixels = treat(code, kind, depth, cam, look, fixed, n, job["depth_kind"], job["bits"])
    frames.write_picture(target, pixels)
    with open(key_path + ".part", "w", encoding="utf-8") as f:
        f.write(key)
    os.replace(key_path + ".part", key_path)
    import resource
    return n, time.time() - began, resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024


def _one_thread():
    for name in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
        os.environ[name] = "1"


def plan(job, look, fixed, pairs, out, force=False):
    """Split the frames into those still to do and those already finished with this look."""
    state = os.path.join(out, STATE)
    todo, done, foreign = [], 0, []
    for n, colour_path, depth_path in pairs:
        target = os.path.join(out, out_name(colour_path))
        key_path = os.path.join(state, os.path.basename(target) + ".key")
        key = key_for(job, look, fixed, n, colour_path, depth_path)
        have = None
        if os.path.isfile(key_path):
            with open(key_path, encoding="utf-8") as f:
                have = f.read()
        if os.path.exists(target) and have is None:
            foreign.append(os.path.basename(target))
        elif os.path.exists(target) and have == key and not force:
            done += 1
            continue
        todo.append((job, look, fixed, n, colour_path, depth_path, target, key_path, key))
    if foreign:
        raise ShotError(f"{out} already holds {len(foreign)} pictures film-haze did not make, such as {foreign[0]}. "
                        "Choose an empty folder")
    return todo, done


def run(job, look, pairs, out, memory_mb=4000, workers=None, force=False, say=print):
    """Treat every frame. Finished frames are kept, so a stopped run carries on where it was."""
    guard_output(out, pairs)
    fixed = settle(job, look, pairs)
    todo, done = plan(job, look, fixed, pairs, out, force)
    os.makedirs(os.path.join(out, STATE), exist_ok=True)
    with open(os.path.join(out, STATE, "used.json"), "w", encoding="utf-8") as f:
        json.dump({"look": look, "settled": fixed}, f, indent=1)
    result = {"done": 0, "kept": done, "peak_mb": 0.0, "workers": 0, "estimate_mb": 0.0, "settled": fixed}
    if not todo:
        return result
    code, _ = frames.read_colour(todo[0][4])
    depth = frames.read_depth(todo[0][5], job["depth_scale"], job["depth_range"])
    one = frame_memory_mb(code.shape[0] * code.shape[1], depth.depth.size)
    del code, depth
    n_workers = min(worker_count(memory_mb, one, max(1, len(os.sched_getaffinity(0)) - 1), workers), len(todo))
    result.update(workers=n_workers, estimate_mb=one)
    say(f"{len(todo)} frames to do, {done} already done, {n_workers} at a time, about {one:.0f} MB each")
    _one_thread()
    import multiprocessing
    pool = ProcessPoolExecutor(n_workers, mp_context=multiprocessing.get_context("spawn"))
    try:
        waiting = [pool.submit(_work, t) for t in todo]
        for job_done in as_completed(waiting):
            n, seconds, peak = job_done.result()
            result["done"] += 1
            result["peak_mb"] = max(result["peak_mb"], peak)
            say(f"frame {n}: {seconds:.1f} s ({result['done']}/{len(todo)})")
    except BrokenProcessPool:
        raise ShotError("a worker was stopped, most likely by lack of memory. Finished frames are kept: "
                        "run the same command with a lower --memory or --workers 1") from None
    finally:
        pool.shutdown(cancel_futures=True)
    return result
