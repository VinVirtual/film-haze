"""Finding, reading and writing frames. Colour comes back as sRGB code values or linear light."""
import os
import re
import subprocess
from dataclasses import dataclass

import numpy as np
from PIL import Image

COLOUR_TYPES = (".png", ".jpg", ".jpeg", ".tif", ".tiff", ".exr")
DEPTH_TYPES = (".exr", ".npy", ".png")
MAX_PIXELS = 8192 * 8192
PNG_HEAD = b"\x89PNG\r\n\x1a\n"


class FrameError(ValueError):
    """A frame is missing, damaged or of the wrong kind."""


@dataclass
class Depth:
    depth: np.ndarray
    sky: np.ndarray = None               # soft share of sky, if the file holds an alpha channel
    world_z: np.ndarray = None


def number_of(path):
    """The last number in a file name: shot2_0040.png is frame 40."""
    found = re.findall(r"\d+", os.path.splitext(os.path.basename(path))[0])
    return int(found[-1]) if found else None


def listing(where, types):
    """{frame number: path} for a folder, or for one file."""
    if os.path.isfile(where):
        if os.path.splitext(where)[1].lower() not in types:
            raise FrameError(f"{where} is not one of {', '.join(types)}")
        n = number_of(where)
        return {0 if n is None else n: where}
    if not os.path.isdir(where):
        raise FrameError(f"no such file or folder: {where}")
    out = {}
    for name in sorted(os.listdir(where)):
        n = number_of(name)
        if os.path.splitext(name)[1].lower() not in types or name.startswith((".", "part_")) or n is None:
            continue
        if n in out:
            raise FrameError(f"two files for frame {n} in {where}: {os.path.basename(out[n])} and {name}")
        out[n] = os.path.join(where, name)
    if not out:
        raise FrameError(f"no numbered {', '.join(types)} files in {where}")
    return dict(sorted(out.items()))


def pair(colour, depth):
    """Match colour frames to depth frames. One depth file serves a whole still-camera shot."""
    if os.path.isfile(depth):
        return [(n, c, depth) for n, c in colour.items()]
    depths = listing(depth, DEPTH_TYPES)
    missing = [n for n in colour if n not in depths]
    if missing:
        show = ", ".join(map(str, missing[:8])) + (" ..." if len(missing) > 8 else "")
        raise FrameError(f"{len(missing)} colour frames have no depth frame: {show}")
    return [(n, c, depths[n]) for n, c in colour.items()]


def ffmpeg():
    import imageio_ffmpeg
    return imageio_ffmpeg.get_ffmpeg_exe()


def _check_size(w, h, path):
    if w * h > MAX_PIXELS:
        raise FrameError(f"{path} is {w}x{h}, which is over the {MAX_PIXELS // 10 ** 6} megapixel limit")


def _png_info(path):
    with open(path, "rb") as f:
        head = f.read(26)
    if len(head) < 26 or head[:8] != PNG_HEAD:
        return None
    return int.from_bytes(head[16:20], "big"), int.from_bytes(head[20:24], "big"), head[24]


def _png16(path, channels):
    """Pillow quietly drops 16-bit colour to 8 bits, so ffmpeg reads those files."""
    w, h, _ = _png_info(path)
    kind = "rgb48le" if channels == 3 else "gray16le"
    run = subprocess.run([ffmpeg(), "-v", "error", "-i", os.path.abspath(path), "-f", "rawvideo", "-pix_fmt", kind, "-"],
                         capture_output=True, stdin=subprocess.DEVNULL)
    data = np.frombuffer(run.stdout, "<u2")
    if data.size != w * h * channels:
        raise FrameError(f"cannot read {path}: {run.stderr.decode(errors='replace').strip()[:200]}")
    return data.reshape((h, w, 3) if channels == 3 else (h, w)).astype(np.float32) / 65535


def read_exr(path):
    """{channel name: array} over every part of the file."""
    import OpenEXR
    try:
        parts = OpenEXR.File(path, separate_channels=True).parts
        out = {}
        for part in parts:
            for name, channel in part.channels.items():
                out.setdefault(name, np.asarray(channel.pixels, np.float32))
    except Exception as e:                                     # the library raises plain RuntimeError and others
        raise FrameError(f"cannot read {path}: {e}") from None
    if not out:
        raise FrameError(f"{path} holds no channels")
    any_channel = next(iter(out.values()))
    _check_size(any_channel.shape[1], any_channel.shape[0], path)
    return out


def _pick(channels, *patterns):
    for p in patterns:
        for name in channels:
            if re.search(p, name, re.I):
                return name
    return None


def read_colour(path):
    """Return (pixels, kind): kind is "code8", "code16" (sRGB code values) or "linear"."""
    if path.lower().endswith(".exr"):
        ch = read_exr(path)
        names = [_pick(ch, rf"(^|combined\.|image\.|rgba?\.){c}$") for c in "RGB"]
        if None in names:
            raise FrameError(f"{path} has no R, G and B channels (it has {', '.join(list(ch)[:8])})")
        return np.nan_to_num(np.stack([ch[n] for n in names], -1), nan=0, posinf=1e4, neginf=0).clip(0, 1e4), "linear"
    try:
        info = _png_info(path)
        if info:
            _check_size(info[0], info[1], path)
            if info[2] == 16:
                return _png16(path, 3), "code16"
        with Image.open(path) as im:
            _check_size(*im.size, path)
            return np.asarray(im.convert("RGB"), np.float32) / 255, "code8"
    except (OSError, SyntaxError) as e:
        raise FrameError(f"cannot read {path}: {e}") from None


def read_depth(path, scale=1.0, near_far=None):
    """Depth in metres. PNG depth needs near_far, the distances of black and white."""
    kind = os.path.splitext(path)[1].lower()
    sky = world_z = None
    if kind == ".exr":
        ch = read_exr(path)
        name = _pick(ch, r"depth\.[zvyr]$", r"(^|\.)z$(?<!position\.z)", r"(^|\.)depth$", r"^[yrv]$")
        if name is None:
            raise FrameError(f"{path} has no depth channel (it has {', '.join(list(ch)[:8])})")
        depth = ch[name]
        if name.lower().split(".")[-2:-1] == ["depth"]:       # alpha means sky only in files film-haze wrote
            alpha, height = _pick(ch, r"(^|\.)a$"), _pick(ch, r"position\.z$")
            sky = 1 - np.clip(ch[alpha], 0, 1) if alpha else None
            if sky is not None and (sky.min() == sky.max() or sky.shape != depth.shape):
                sky = None                                     # an opaque film says nothing about the sky
            world_z = ch[height] if height else None
    elif kind == ".npy":
        try:
            depth = np.load(path, allow_pickle=False)          # never unpickle a file from elsewhere
        except (OSError, ValueError) as e:
            raise FrameError(f"cannot read {path}: {e}") from None
    else:
        if near_far is None:
            raise FrameError("PNG depth needs --depth-range NEAR FAR, the distances that black and white stand for")
        info = _png_info(path)
        if not info or info[2] != 16:
            raise FrameError(f"{path} is an 8-bit depth picture; 256 steps are too few and would band. Use EXR")
        depth = near_far[0] + _png16(path, 1) * (near_far[1] - near_far[0])
    if depth.ndim != 2 or min(depth.shape) < 2 or depth.dtype.kind not in "fiu":
        raise FrameError(f"{path} should hold one number per pixel, it holds {depth.dtype} {depth.shape}")
    _check_size(depth.shape[1], depth.shape[0], path)
    depth = depth.astype(np.float32) * scale
    return Depth(depth, sky, None if world_z is None else world_z * scale)


def write_picture(path, pixels):
    """Write 8 or 16 bit RGB. The file appears only once it is complete."""
    part = os.path.join(os.path.dirname(path), f".part-{os.getpid()}-{os.path.basename(path)}")
    try:
        if pixels.dtype == np.uint16:
            h, w = pixels.shape[:2]
            run = subprocess.run([ffmpeg(), "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb48le", "-s", f"{w}x{h}",
                                  "-i", "-", "-frames:v", "1", "-pix_fmt", "rgb48be", "-f", "image2", "-c:v", "png",
                                  "-update", "1", part], input=pixels.astype("<u2").tobytes(), capture_output=True)
            if run.returncode:
                raise FrameError(f"cannot write {path}: {run.stderr.decode(errors='replace')[:200]}")
        else:
            extra = {"quality": 94, "subsampling": 0} if path.lower().endswith((".jpg", ".jpeg")) else {"compress_level": 4}
            Image.fromarray(pixels).save(part, "JPEG" if "quality" in extra else "PNG", **extra)
        os.replace(part, path)
    finally:
        if os.path.exists(part):
            os.unlink(part)
