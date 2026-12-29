"""Small image maths on float32 arrays (height, width[, channels]). numpy and Pillow only."""
import numpy as np
from PIL import Image


def to_linear(v):
    """sRGB code values 0..1 to linear light."""
    v = np.asarray(v, np.float32)
    return np.where(v <= 0.04045, v / 12.92, ((np.maximum(v, 0) + 0.055) / 1.055) ** 2.4).astype(np.float32)


def to_srgb(v):
    v = np.clip(np.asarray(v, np.float32), 0, None)
    return np.where(v <= 0.0031308, v * 12.92, 1.055 * np.maximum(v, 1e-9) ** (1 / 2.4) - 0.055).astype(np.float32)


def luminance(c):
    return c[..., 0] * 0.2126 + c[..., 1] * 0.7152 + c[..., 2] * 0.0722


def resize(img, size, how=Image.BILINEAR):
    """Resize a float image to (width, height). Pillow averages properly when shrinking."""
    if (img.shape[1], img.shape[0]) == tuple(size):
        return img
    if img.ndim == 2:
        return np.asarray(Image.fromarray(img.astype(np.float32)).resize(size, how), np.float32)
    return np.stack([resize(img[..., i], size, how) for i in range(img.shape[2])], -1)


def _kernel(sigma):
    r = max(1, int(np.ceil(sigma * 3)))
    x = np.arange(-r, r + 1, dtype=np.float32)
    k = np.exp(-0.5 * (x / sigma) ** 2)
    return k / k.sum(), r


def _blur_small(img, sigma):
    k, r = _kernel(sigma)
    for axis in (0, 1):
        pad = [(0, 0)] * img.ndim
        pad[axis] = (r, r)
        p = np.pad(img, pad, mode="edge")
        n = img.shape[axis]
        total = np.zeros_like(img)
        for i, w in enumerate(k):
            cut = [slice(None)] * img.ndim
            cut[axis] = slice(i, i + n)
            total += w * p[tuple(cut)]
        img = total
    return img


def blur(img, sigma):
    """Gaussian blur. Borders repeat the edge pixel, so they neither darken nor brighten."""
    img = np.asarray(img, np.float32)
    if sigma < 0.05:
        return img
    if sigma <= 3:
        return _blur_small(img, sigma)
    h, w = img.shape[:2]
    pad = int(np.ceil(sigma * 2.5))                           # shrink, blur, grow, on a padded copy
    f = 2 ** int(np.floor(np.log2(sigma / 1.5)))
    pad = (pad + f - 1) // f * f
    extra_h, extra_w = (-h) % f, (-w) % f
    p = np.pad(img, [(pad, pad + extra_h), (pad, pad + extra_w)] + [(0, 0)] * (img.ndim - 2), mode="edge")
    small = resize(p, (p.shape[1] // f, p.shape[0] // f), Image.BOX)
    inner = np.sqrt(max((sigma / f) ** 2 - 1 / 6 - 1 / 12, 0.25))
    big = resize(_blur_small(small, inner), (p.shape[1], p.shape[0]))
    return big[pad:pad + h, pad:pad + w]


def window_min_max(v, radius):
    """Smallest and largest value within a square window."""
    low = high = v
    for axis in (0, 1):
        for _ in range(int(radius)):
            pad = [(0, 0), (0, 0)]
            pad[axis] = (1, 1)
            a, b = np.pad(low, pad, mode="edge"), np.pad(high, pad, mode="edge")
            n = v.shape[axis]
            cut = [tuple(slice(i, i + n) if ax == axis else slice(None) for ax in (0, 1)) for i in range(3)]
            low = np.minimum(np.minimum(a[cut[0]], a[cut[1]]), a[cut[2]])
            high = np.maximum(np.maximum(b[cut[0]], b[cut[1]]), b[cut[2]])
    return low, high


def smoothstep(a, b, x):
    t = np.clip((x - a) / (b - a), 0, 1)
    return t * t * (3 - 2 * t)
