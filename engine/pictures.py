"""Before/after pictures, contact sheets and MP4 files."""
import math
import os
import subprocess

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from . import finish, frames, images

INK, PAPER = (242, 240, 235), (18, 19, 21)


def as_picture(path, size=None):
    code, kind = frames.read_colour(path)
    pic = finish.quantise(images.to_srgb(code) if kind == "linear" else code, 0, dither=False)
    im = Image.fromarray(pic)
    return im if size is None or im.size == size else im.resize(size, Image.LANCZOS)


def _font(size):
    return ImageFont.load_default(size=max(10, int(size)))


def _label(draw, xy, text, size, anchor):
    draw.text(xy, text, fill=INK, font=_font(size), anchor=anchor, stroke_width=max(1, size // 12), stroke_fill=PAPER)


def split_picture(before, after, at=0.5, labels=("Before", "After")):
    """Before on the left of the line, after on the right."""
    w, h = after.size
    x = int(round(min(max(at, 0), 1) * w))
    out = after.copy()
    out.paste(before.resize(after.size, Image.LANCZOS).crop((0, 0, x, h)), (0, 0))
    draw = ImageDraw.Draw(out)
    if 0 < x < w:
        draw.rectangle((x - 1, 0, x, h), fill=INK)
    size = max(12, h // 30)
    if labels and x > w * 0.16:
        _label(draw, (size, size), labels[0], size, "lt")
    if labels and x < w * 0.84:
        _label(draw, (w - size, size), labels[1], size, "rt")
    return out


def stacked_picture(before, after, labels=("Before", "After")):
    """Both whole pictures, one above the other."""
    w, h = after.size
    gap = max(4, h // 90)
    out = Image.new("RGB", (w, h * 2 + gap), PAPER)
    out.paste(before.resize(after.size, Image.LANCZOS), (0, 0))
    out.paste(after, (0, h + gap))
    size = max(12, h // 30)
    draw = ImageDraw.Draw(out)
    for text, y in zip(labels, (0, h + gap)):
        _label(draw, (size, y + size), text, size, "lt")
    return out


def pair_crops(before, after, boxes, zoom=3):
    """Matching crops at whole-number zoom, to look for outlines."""
    rows = []
    for x, y, w, h in boxes:
        row = [im.crop((x, y, x + w, y + h)).resize((w * zoom, h * zoom), Image.NEAREST) for im in (before, after)]
        rows.append(row)
    width = max(r[0].width for r in rows) * 2 + 6
    out = Image.new("RGB", (width, sum(r[0].height + 6 for r in rows) - 6), PAPER)
    y = 0
    for a, b in rows:
        out.paste(a, (0, y))
        out.paste(b, (width // 2 + 3, y))
        y += a.height + 6
    return out


def contact_sheet(paths, columns=4, width=1600, limit=24):
    """An even spread of frames on one page, numbered."""
    if not paths:
        raise frames.FrameError("no pictures for the sheet")
    keys = list(paths)
    if len(keys) > limit:
        keys = [keys[round(i * (len(keys) - 1) / (limit - 1))] for i in range(limit)]
    columns = max(1, min(columns, len(keys)))
    gap = 8
    cell = (width - gap * (columns + 1)) // columns
    first = as_picture(paths[keys[0]])
    tall = round(cell * first.height / first.width)
    rows = math.ceil(len(keys) / columns)
    out = Image.new("RGB", (width, rows * (tall + gap) + gap), PAPER)
    draw = ImageDraw.Draw(out)
    for i, n in enumerate(keys):
        x, y = gap + (i % columns) * (cell + gap), gap + (i // columns) * (tall + gap)
        out.paste(as_picture(paths[n], (cell, tall)), (x, y))
        _label(draw, (x + 8, y + tall - 8), str(n), max(12, tall // 14), "ls")
    return out


def wipe_at(i, total):
    """Where the line stands: it swings slowly from side to side and ends where it began."""
    return 0.5 + 0.34 * math.sin(2 * math.pi * i / max(1, total))


def write_video(pictures, size, out, fps=24, quality=17, ten_bit=False):
    """Encode RGB pictures. High quality on purpose: H.264 turns grain and skies to mush first."""
    w, h = size[0] // 2 * 2, size[1] // 2 * 2
    stem, ext = os.path.splitext(out)
    part = f"{stem}.part{ext}"
    pix = "yuv420p10le" if ten_bit else "yuv420p"
    cmd = [frames.ffmpeg(), "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{w}x{h}", "-r", str(fps),
           "-i", "-", "-vf", "scale=out_color_matrix=bt709:out_range=tv", "-c:v", "libx264", "-preset", "slow",
           "-crf", str(quality), "-tune", "grain", "-pix_fmt", pix, "-threads", "2", "-colorspace", "bt709",
           "-color_primaries", "bt709", "-color_trc", "bt709", "-movflags", "+faststart", part]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=subprocess.PIPE)
    count = 0
    try:
        for im in pictures:
            proc.stdin.write(np.asarray(im.crop((0, 0, w, h)), np.uint8).tobytes())
            count += 1
        proc.stdin.close()
        problem = proc.stderr.read().decode(errors="replace")
        if proc.wait() or not count:
            raise frames.FrameError(f"ffmpeg could not write {out}: {problem.strip()[:300] or 'no frames'}")
        os.replace(part, out)
    except BrokenPipeError:
        raise frames.FrameError(f"ffmpeg stopped: {proc.stderr.read().decode(errors='replace')[:300]}") from None
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait()
        if os.path.exists(part):
            os.unlink(part)
    return count
