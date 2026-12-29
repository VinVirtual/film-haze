"""How much haze lies in front of every pixel, and what colour it is.

Light from an object fades with distance as exp(-density x distance) (Beer-Lambert), and the
air adds its own light in its place. "Visibility" is the distance where 2 percent of the
contrast is left, so density = 3.912 / visibility. Air that thins with height is summed
exactly along each line of sight.
"""
import numpy as np

from . import images

CONTRAST_LIMIT = 3.912                       # -ln(0.02)
SKY_DISTANCE = 1e9                           # Cycles writes 1e10 where there is nothing
WAVELENGTHS = (610.0, 550.0, 465.0)          # red, green, blue in nanometres
TOWARD_LIGHT_GAIN = 1.2                      # haze seen against the light is brighter


def default_camera(width, height, fov=45.0, camera_height=2.0, pitch=0.0):
    """A level camera, for renders that come with no camera.json."""
    t = np.tan(np.radians(fov) / 2)
    p = np.radians(pitch)
    return {"position": [0, 0, camera_height], "right": [1, 0, 0],
            "up": [0, -float(np.sin(p)), float(np.cos(p))], "back": [0, -float(np.cos(p)), -float(np.sin(p))],
            "tan_x": float(t), "tan_y": float(t * height / width), "centre": [0, 0]}


def rays(cam, width, height):
    """Unit view directions in the world, and ray length per unit of depth along the axis."""
    x = cam["centre"][0] + (2 * (np.arange(width, dtype=np.float32) + 0.5) / width - 1) * cam["tan_x"]
    y = cam["centre"][1] + (1 - 2 * (np.arange(height, dtype=np.float32) + 0.5) / height) * cam["tan_y"]
    x, y = np.meshgrid(x, y)
    length = np.sqrt(1 + x * x + y * y)
    right, up, back = (np.asarray(cam[k], np.float32) for k in ("right", "up", "back"))
    d = (x[..., None] * right + y[..., None] * up - back) / length[..., None]
    return d.astype(np.float32), length.astype(np.float32)


def sky_mask(depth):
    """True where the depth holds nothing: infinite, not a number, zero or absurdly far."""
    with np.errstate(invalid="ignore"):
        return ~(np.isfinite(depth) & (depth > 0) & (depth < SKY_DISTANCE))


def optical_depth(distance, up_part, camera_z, look, fixed):
    """Total haze along each ray. up_part is the vertical part of the unit view direction."""
    h, air = look["haze"], look["height"]
    density = CONTRAST_LIMIT / fixed["visibility"] * h["strength"]
    d = np.maximum(distance - h["start"], 0)
    even = density * d
    if air["amount"] == 0:
        return even
    fall = fixed["falloff"]
    first = camera_z + up_part * h["start"]
    u = np.clip(up_part * d / fall, -30, None)
    small = np.abs(u) < 1e-4
    mean = np.where(small, 1 - u / 2, -np.expm1(-u) / np.where(small, 1, u))
    at_start = np.exp(np.clip(-(first - fixed["base"]) / fall, -60, 3))
    return (1 - air["amount"]) * even + air["amount"] * even * at_start * mean


def veil(depth, sky, dirs, length, camera_z, look, fixed, depth_kind="z",
         world_z=None):
    """Share of each pixel hidden by haze, 0 clear to 1 hidden.

    sky may be soft (0 to 1). world_z, if the render has it, replaces the height worked out
    from the camera.
    """
    nothing = sky_mask(depth)
    sky = nothing.astype(np.float32) if sky is None else np.maximum(sky, nothing)
    distance = np.where(nothing, 0, depth)
    if depth_kind == "z":
        distance = distance * length
    rise = dirs[..., 2]
    if world_z is not None:
        rise = np.where(nothing, 0, world_z - camera_z) / np.maximum(distance, 1e-6)
        rise = np.clip(rise, -1, 1)
    tau = optical_depth(distance.astype(np.float32), rise, camera_z, look, fixed)
    solid = np.minimum(-np.expm1(-tau), look["haze"]["limit"])
    return ((1 - sky) * solid + sky * sky_veil(dirs, look, fixed.get("light"))).astype(np.float32)


def light_lobe(dirs, look, toward):
    """How strongly haze scatters light at the camera: 1 straight at the light, less all round."""
    g = look["light"]["spread"]
    cos = dirs @ np.asarray(toward, np.float32)
    return ((1 - g) ** 2 / (1 + g * g - 2 * g * cos)) ** 1.5


def sky_veil(dirs, look, toward=None):
    """The sky already holds its own air, so it only gets a band of haze at the horizon.

    Haze round the light covers the sky too. Without that, far hills would come out brighter
    than the sky behind them.
    """
    elevation = np.degrees(np.arcsin(np.clip(dirs[..., 2], -1, 1)))
    share = look["sky"]["amount"] * np.exp(-np.maximum(elevation, 0) / look["sky"]["horizon"])
    if toward is not None and look["light"]["amount"] > 0:
        share = 1 - (1 - share) * (1 - 0.8 * look["light"]["amount"] * light_lobe(dirs, look, toward))
    return look["haze"]["strength"] * share


def channel_powers(look):
    """Red haze is thinner than blue haze: exponents for the light that gets through."""
    a = look["haze"]["wavelength"]
    return np.array([(WAVELENGTHS[1] / w) ** a for w in WAVELENGTHS], np.float32)


def haze_colour(dirs, look, fixed):
    """Linear haze colour per pixel, shifted toward the light where the view faces it."""
    base = np.asarray(fixed["colour"], np.float32)
    amount, toward = look["light"]["amount"], fixed.get("light")
    if amount == 0 or toward is None:
        return np.broadcast_to(base, dirs.shape)
    light = images.to_linear(look["light"]["colour"])
    light = light / max(float(images.luminance(light)), 1e-4) * float(images.luminance(base)) * TOWARD_LIGHT_GAIN
    mix = (amount * light_lobe(dirs, look, toward))[..., None]
    return (base * (1 - mix) + light * mix).astype(np.float32)
