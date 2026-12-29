"""Put haze on a picture without drawing outlines round objects.

An edge pixel of a finished frame is a blend of what is in front and what is behind, but the
depth pass holds only one distance for it. Using that distance gives a dark or bright line
round everything, and dots along thin wires. Here every pixel near a jump in haze is split
into its two sides, each side gets its own haze, and the two are put back together.
"""
import numpy as np
from PIL import Image

from . import images

JUMP = (0.02, 0.06)                          # difference in haze that starts, and fully counts as, an edge
CHUNK = 30000                                # edge pixels solved at once, to keep memory low
SAME_LAYER = 0.12                            # veil difference, as a share of the jump, within one side
PIXEL_FILTER = 0.5                           # how far a renderer lets one pixel see into the next
CONTRAST = 0.03                              # colour difference (linear) needed to trust the colours


def fit(v, size):
    """Bring a veil at depth size to colour size: mean, lowest and highest in each pixel."""
    w, h = size
    if v.shape == (h, w):
        return v, v, v
    fx, fy = v.shape[1] / w, v.shape[0] / h
    if fx >= 1 and fy >= 1:
        nx, ny = max(1, round(fx)), max(1, round(fy))
        if v.shape != (h * ny, w * nx):
            v = images.resize(v, (w * nx, h * ny), Image.NEAREST)
        blocks = v.reshape(h, ny, w, nx)
        return blocks.mean((1, 3)), blocks.min((1, 3)), blocks.max((1, 3))
    near = images.resize(v, size, Image.NEAREST)
    low, high = images.window_min_max(near, 1 + int(1 / min(fx, fy)))
    smooth = np.where(high - low > JUMP[0], near, images.resize(v, size))    # never a half-way value at an edge
    return smooth, smooth, smooth


def spread_blurred(mean, z_near, dof, strength=1.0):
    """Let out-of-focus near things carry their thin haze as far as their blur reaches.

    Returns the corrected veil and how much of each pixel the blurred things cover.
    """
    height, width = mean.shape
    cover_all = np.zeros_like(mean)
    if not dof or strength == 0:
        return mean, cover_all
    metres = dof.get("unit_scale", 1.0)
    focus, lens = dof["focus"] * metres, dof["lens_mm"] / 1000
    if focus <= lens or dof["fstop"] <= 0:
        return mean, cover_all
    z = np.maximum(z_near * metres, lens)
    circle = lens * lens / (dof["fstop"] * (focus - lens)) * np.maximum(focus - z, 0) / z
    radius = strength * circle / 2 / (dof["sensor_mm"] / 1000) * width
    near = radius > 1.2
    if not near.any():
        return mean, cover_all
    reach = float(min(radius.max(), width / 8))
    clear = (~near).astype(np.float32)                       # what the haze is like behind them
    weight = images.blur(clear, reach)
    behind = np.where(near, images.blur(mean * clear, reach) / np.maximum(weight, 1e-3), mean)
    out = np.where(near & (weight < 2e-3), mean, behind)
    low = 1.2
    layers = []
    while low < reach * 1.001:
        layers.append((low, low * 2))
        low *= 2
    for a, b in layers:                                      # least blurred first, nearest on top
        part = ((radius > a) & (radius <= b if b < reach else True) & near).astype(np.float32)
        if not part.any():
            continue
        sigma = 0.55 * float((radius * part).sum() / part.sum())
        cover = images.blur(part, sigma)
        value = images.blur(mean * part, sigma) / np.maximum(cover, 1e-4)
        cover = np.clip(cover, 0, 1)
        out = out * (1 - cover) + value * cover
        cover_all = 1 - (1 - cover_all) * (1 - cover)
    return out.astype(np.float32), cover_all.astype(np.float32)


def apply(colour, mean, low, high, haze_colour, powers, radius=2, soft=None, detail=1):
    """Return the hazed picture. colour and haze_colour are linear.

    detail is how many depth samples lie along the side of one colour pixel. The more there
    are, the more the depth is believed about how an edge pixel is shared out.
    """
    clear = np.power(1 - mean[..., None], powers)
    out = colour * clear + haze_colour * (1 - clear)
    radius = int(round(radius))
    if radius < 1:
        return out
    close = max(1, radius - 1)                               # how far the blend of an edge can reach
    lo, hi = images.window_min_max(low, close)[0], images.window_min_max(high, close)[1]
    gap = hi - lo
    weight = images.smoothstep(*JUMP, gap)
    if soft is not None:
        weight = weight * (1 - images.smoothstep(0.0, 0.1, soft))
    ys, xs = np.nonzero(weight > 0)
    for i in range(0, len(ys), CHUNK):
        y, x = ys[i:i + CHUNK], xs[i:i + CHUNK]
        fixed = _two_sides(colour, mean, low, high, lo[y, x], gap[y, x], haze_colour[y, x], powers, y, x, radius, detail)
        w = weight[y, x][:, None]
        out[y, x] = out[y, x] * (1 - w) + fixed * w
    return out


def _two_sides(colour, mean, low, high, lo, gap, air, powers, y, x, radius, detail):
    """Side A is the clearer one, side B the hazier one."""
    h, w = mean.shape
    steps = np.arange(-radius, radius + 1)
    dy, dx = (a.ravel() for a in np.meshgrid(steps, steps, indexing="ij"))
    ny, nx = np.clip(y[:, None] + dy, 0, h - 1), np.clip(x[:, None] + dx, 0, w - 1)
    tight = np.maximum(np.abs(dy), np.abs(dx)) <= max(1, radius - 1)
    near = np.exp(-(dy * dy + dx * dx) / (2.0 * radius * radius)).astype(np.float32)
    gap = np.maximum(gap, 1e-6)
    share = np.clip((lo[:, None] + gap[:, None] - mean[ny, nx]) / gap[:, None], 0, 1)
    # a third layer in the window, such as a hill between a mast and the sky, belongs to neither side
    in_a = np.exp(-((low[ny, nx] - lo[:, None]) / (SAME_LAYER * gap[:, None])) ** 2)
    in_b = np.exp(-((high[ny, nx] - lo[:, None] - gap[:, None]) / (SAME_LAYER * gap[:, None])) ** 2)
    wa, wb = share ** 2 * near * in_a + 1e-6, (1 - share) ** 2 * near * in_b + 1e-6
    c = colour[ny, nx]
    here = colour[y, x]
    a, b = _average(c, wa), _average(c, wb)
    a, b = _purer(c, wa, wb, a, b)
    line = a - b
    size = (line * line).sum(1)
    by_colour = ((here - b) * line).sum(1) / np.maximum(size, 1e-8)
    trust = size / (size + CONTRAST ** 2)
    others = (np.maximum(0, 1 - in_a - in_b) * near * tight).sum(1) / (near * tight).sum()
    trust = trust * (1 - images.smoothstep(0.05, 0.3, others))   # three layers: colour cannot tell them apart
    own = share[:, len(dy) // 2]
    blend = np.exp(-(dy * dy + dx * dx) / (2 * PIXEL_FILTER ** 2)).astype(np.float32)
    by_depth = (share * blend).sum(1) / blend.sum()
    if detail > 1:                                           # finer depth measures the share by itself
        least, most = np.minimum(own, by_depth), np.maximum(own, by_depth)
        by_colour = np.clip(by_colour, least - 1.2 / detail ** 2, most + 1.2 / detail ** 2)
        by_depth = (own + by_depth) / 2
    part = trust * np.clip(by_colour, 0, 1) + (1 - trust) * by_depth
    part = np.clip(part, share[:, tight].min(1), share[:, tight].max(1))    # far from the edge, depth decides
    va = np.where(own > 0.5, low[y, x], _average(low[ny, nx][..., None], wa)[:, 0])
    vb = np.where(own < 0.5, high[y, x], _average(high[ny, nx][..., None], wb)[:, 0])
    ta, tb = np.power(1 - va[:, None], powers), np.power(1 - vb[:, None], powers)
    middle = images.smoothstep(0.08, 0.2, np.minimum(own, 1 - own))
    whole = 1 - np.clip((high[y, x] - low[y, x]) / (0.3 * gap), 0, 1)
    alone = (middle * whole)[:, None]                        # this pixel is that third layer itself
    part = part[:, None]
    both = part * ta + (1 - part) * tb
    rest = here - part * a - (1 - part) * b
    split = part * a * ta + (1 - part) * b * tb + rest * both + air * (1 - both)
    clear = np.power(1 - mean[y, x][:, None], powers)
    return split * (1 - alone) + (here * clear + air * (1 - clear)) * alone


def _average(values, weights):
    return (values * weights[..., None]).sum(1) / weights.sum(1)[:, None]


def _purer(c, wa, wb, a, b):
    """Lean each side toward its least mixed pixels, so that a thin wire keeps its own colour."""
    line = a - b
    size = np.maximum((line * line).sum(1), 1e-8)
    along = np.clip(((c - b[:, None]) * line[:, None]).sum(2) / size[:, None], -1, 2)
    lean = np.exp(3 * along)
    return _average(c, wa * lean), _average(c, wb / lean)
