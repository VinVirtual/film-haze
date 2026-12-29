"""The lens and film steps. Linear light in, 0..1 sRGB code values out."""
import numpy as np

from . import images

GLOW_LAYERS = ((0.3, 0.5), (1.0, 0.32), (2.6, 0.18))       # size, share: a tight core and a wide veil
GRAIN_FLOOR = 0.35                                          # grain left in pure black and white


def deband(code, amount):
    """Turn the 8-bit steps of a flat gradient back into a slope. code is 0..1 sRGB."""
    if amount == 0:
        return code
    smooth = images.blur(code, 6)
    off = np.abs(code - smooth).max(-1)
    off = images.window_min_max(off, 2)[1] * 255
    w = amount * (1 - images.smoothstep(1.0, 2.0, off))
    return code + (smooth - code) * w[..., None]


def glow(c, look):
    g = look["glow"]
    if g["amount"] == 0:
        return c
    lum = images.luminance(c)
    knee = 0.25 * g["threshold"] + 1e-4
    soft = np.clip(lum - g["threshold"] + knee, 0, 2 * knee) ** 2 / (4 * knee)
    keep = np.maximum(soft, lum - g["threshold"]) / np.maximum(lum, 1e-5)
    bright = np.minimum(c * keep[..., None], 8)
    size = g["size"] * c.shape[0]
    total = sum(share * images.blur(bright, size * k) for k, share in GLOW_LAYERS)
    return c + g["amount"] * total * images.to_linear(g["tint"])


def soften(c, amount):
    """A real lens is never as sharp as a render, least of all in the corners."""
    if amount == 0:
        return c
    lines = max(c.shape[0] / 1080, 0.5)
    r2 = _radius(c.shape)[..., None] ** 2
    weight = amount * (0.7 + 0.3 * r2)
    return c + (images.blur(c, 1.1 * lines) - c) * weight


def _radius(shape):
    """Distance from the centre, 1 in the corners."""
    h, w = shape[:2]
    y = (np.arange(h, dtype=np.float32) + 0.5 - h / 2)[:, None]
    x = (np.arange(w, dtype=np.float32) + 0.5 - w / 2)[None]
    return np.sqrt(x * x + y * y) / np.hypot(h / 2, w / 2)


def _sample(img, y, x):
    h, w = img.shape
    y0, x0 = np.clip(np.floor(y).astype(np.int32), 0, h - 2), np.clip(np.floor(x).astype(np.int32), 0, w - 2)
    fy, fx = np.clip(y - y0, 0, 1), np.clip(x - x0, 0, 1)
    top = img[y0, x0] * (1 - fx) + img[y0, x0 + 1] * fx
    low = img[y0 + 1, x0] * (1 - fx) + img[y0 + 1, x0 + 1] * fx
    return top * (1 - fy) + low * fy


def split(c, pixels):
    """Colour split that grows with the cube of the radius: none in the middle.

    Green and blue are only ever read from further in, never from outside the picture, so
    the border cannot pick up a coloured frame.
    """
    if pixels == 0:
        return c
    h, w = c.shape[:2]
    corner = np.hypot(h / 2, w / 2)
    move = pixels * h / 1080 / corner * _radius(c.shape) ** 2       # as a share of the radius
    y = np.arange(h, dtype=np.float32)[:, None] - (h - 1) / 2
    x = np.arange(w, dtype=np.float32)[None] - (w - 1) / 2
    out = c.copy()
    for channel, part in ((1, 0.5), (2, 1.0)):
        k = 1 - move * part
        out[..., channel] = _sample(c[..., channel], y * k + (h - 1) / 2, x * k + (w - 1) / 2)
    return out


def roll_off(c, amount):
    """Ease highlights toward white in place of a hard clip. Untouched below the knee."""
    if amount == 0:
        return c
    knee = 1 - 0.6 * amount
    room = 1 - knee
    return np.where(c > knee, knee + room * -np.expm1(-(c - knee) / room), c)


def tone(c, look):
    """Exposure, saturation and roll-off in linear light, then contrast and lift on code values."""
    t = look["tone"]
    if t["exposure"]:
        c = c * 2.0 ** t["exposure"]
    if t["saturation"] != 1:
        grey = images.luminance(c)[..., None]
        c = np.maximum(grey + (c - grey) * t["saturation"], 0)
    code = np.clip(images.to_srgb(roll_off(c, t["roll_off"])), 0, 1)
    if t["contrast"]:
        code = code + 3 * t["contrast"] * code * (1 - code) * (code - 0.42)
    return t["lift"] + code * (1 - t["lift"]) if t["lift"] else code


def _field(rng, h, w, size):
    n = images.blur(rng.standard_normal((h, w), dtype=np.float32), size / 2.355)
    n -= n.mean()                                            # the same strength and no brightness
    return n / max(float(n.std()), 1e-6)                     # change in every frame


def grain(code, look, frame):
    """New grain for every frame, from the seed and the frame number and nothing else.

    A pattern that stays or slides reads as dirt on the lens. Independent frames read as film.
    """
    g = look["grain"]
    if g["amount"] == 0:
        return code
    h, w = code.shape[:2]
    rng = np.random.default_rng([g["seed"], abs(int(frame)), 1])
    size = g["size"] * max(h / 1080, 0.5)
    lum = np.clip(images.luminance(code), 0, 1)
    weight = GRAIN_FLOOR + (1 - GRAIN_FLOOR) * np.sqrt(4 * lum * (1 - lum))
    out = code + (g["amount"] * weight * _field(rng, h, w, size))[..., None]
    if g["colour"]:
        for i in range(3):
            out[..., i] += g["amount"] * g["colour"] * weight * _field(rng, h, w, size)
    return out


def quantise(code, frame, seed=1, bits=8, dither=True):
    """Round to whole codes with triangular noise, so a slow gradient does not turn into steps."""
    top = 2 ** bits - 1
    v = np.clip(code, 0, 1) * top
    if dither:
        rng = np.random.default_rng([seed, abs(int(frame)), 2])
        noise = rng.random(v.shape, dtype=np.float32) + rng.random(v.shape, dtype=np.float32) - 1
        v = v + noise
    return np.clip(np.rint(v), 0, top).astype(np.uint8 if bits == 8 else np.uint16)


def finish(c, look, frame):
    lens = look["lens"]
    c = soften(glow(c, look), lens["softness"])
    c = split(c, lens["split"])
    if lens["vignette"]:
        c = c * (1 - 0.6 * lens["vignette"] * _radius(c.shape)[..., None] ** 2.5)
    return grain(tone(c, look), look, frame)
