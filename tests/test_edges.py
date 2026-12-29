"""Outlines, wires and blurred things: the parts that simple depth haze gets wrong."""
import numpy as np
import pytest
from PIL import Image

from engine import edges, images

POWERS = np.ones(3, np.float32)
AIR = np.array([0.6, 0.62, 0.66], np.float32)
NEAR, FAR, SKY = (np.array(c, np.float32) for c in ([0.02, 0.03, 0.03], [0.10, 0.12, 0.09], [0.45, 0.5, 0.6]))


def scene(shape, front, back, v_front, v_back, big=8):
    """Render a mask at 8 times the size. Returns the colour frame, one-sample veil and the true answer."""
    h, w = shape.shape[0] // big, shape.shape[1] // big
    cover = shape.reshape(h, big, w, big).mean((1, 3))[..., None].astype(np.float32)
    colour = cover * front + (1 - cover) * back
    veil = np.where(shape[big // 2::big, big // 2::big], v_front, v_back).astype(np.float32)
    front_done = front * (1 - v_front) + AIR * v_front
    back_done = back * (1 - v_back) + AIR * v_back
    return colour, veil, cover * front_done + (1 - cover) * back_done


def slanted_edge(n=60, big=8):
    y, x = np.mgrid[:n * big, :n * big]
    return x + 0.37 * y < 0.65 * n * big


def wire(n=60, big=8, thick=5):
    y, x = np.mgrid[:n * big, :n * big]
    return np.abs(y - 0.23 * x - 0.3 * n * big) < thick / 2


def simple(colour, veil):
    v = veil[..., None]
    return colour * (1 - v) + AIR * v


def treated(colour, veil, radius=2, detail=1):
    air = np.broadcast_to(AIR, colour.shape)
    return edges.apply(colour, *edges.fit(veil, (colour.shape[1], colour.shape[0])), air, POWERS, radius, None, detail)


def worst(a, b):
    """Largest error in 8-bit sRGB codes, away from the picture border."""
    return float(np.abs(images.to_srgb(a) - images.to_srgb(b))[4:-4, 4:-4].max() * 255)


@pytest.mark.parametrize("back, v_back", [(FAR, 0.85), (SKY, 0.4)])
def test_no_outline_on_a_slanted_edge(back, v_back):
    colour, veil, truth = scene(slanted_edge(), NEAR, back, 0.05, v_back)
    assert worst(simple(colour, veil), truth) > 12            # the fault is there without the fix
    assert worst(treated(colour, veil), truth) < 5


def test_edge_pixels_stay_between_their_two_sides():
    colour, veil, _ = scene(slanted_edge(), NEAR, SKY, 0.05, 0.4)
    out = treated(colour, veil)[4:-4, 4:-4]
    sides = [NEAR * 0.95 + AIR * 0.05, SKY * 0.6 + AIR * 0.4]
    assert out.min() >= min(s.min() for s in sides) - 0.01 and out.max() <= max(s.max() for s in sides) + 0.01


def test_a_thin_wire_against_the_sky_is_not_dotted():
    colour, veil, truth = scene(wire(), NEAR, SKY, 0.1, 0.6)
    line = (truth.sum(-1) < truth.sum(-1).max() - 0.05)
    error_simple = np.abs(simple(colour, veil) - truth).sum(-1)[line]
    error_fixed = np.abs(treated(colour, veil) - truth).sum(-1)[line]
    assert error_fixed.mean() < error_simple.mean() * 0.4


def test_a_dark_wire_over_a_dark_busy_background_stays_even():
    """Colour says nothing here. Four depth samples a side do."""
    big = wire(thick=4)
    y, x = np.mgrid[:60, :60]
    back = np.where(((x // 7) % 2)[..., None], [0.10, 0.03, 0.02], [0.02, 0.03, 0.03]).astype(np.float32)
    cover = big.reshape(60, 8, 60, 8).mean((1, 3))[..., None]
    colour = (cover * NEAR + (1 - cover) * back).astype(np.float32)
    veil = np.where(big[1::2, 1::2], 0.1, 0.8).astype(np.float32)
    truth = cover * (NEAR * 0.9 + AIR * 0.1) + (1 - cover) * (back * 0.2 + AIR * 0.8)
    assert worst(treated(colour, veil, detail=4), truth) < 40
    line = cover[..., 0] > 0.2
    error = np.abs(treated(colour, veil, detail=4) - truth).sum(-1)[line]
    assert error.mean() < 0.06


def test_flat_areas_are_exactly_the_plain_formula():
    colour, veil, _ = scene(slanted_edge(), NEAR, FAR, 0.05, 0.85)
    a, b = simple(colour, veil), treated(colour, veil)
    assert np.allclose(a[:, :8], b[:, :8], atol=1e-6) and np.allclose(a[-8:, -8:], b[-8:, -8:], atol=1e-6)


def test_a_smooth_slope_is_not_taken_for_an_edge():
    veil = np.linspace(0, 0.9, 120, dtype=np.float32)[None].repeat(20, 0)
    colour = np.random.default_rng(1).random((20, 120, 3)).astype(np.float32)
    assert np.allclose(treated(colour, veil), simple(colour, veil), atol=1e-6)


def test_a_third_layer_keeps_its_own_haze():
    colour = np.zeros((20, 30, 3), np.float32) + SKY          # mast, then a hill, then sky
    colour[:, 12:18] = NEAR
    colour[:, :12] = NEAR
    veil = np.full((20, 30), 0.9, np.float32)
    veil[:, 12:18] = 0.6
    veil[:, :12] = 0.05
    hill = treated(colour, veil)[10, 13:17, 0]                # its outer pixels may ease into the mast
    assert np.allclose(hill, NEAR[0] * 0.4 + AIR[0] * 0.6, atol=0.02)


def test_no_haze_changes_nothing():
    colour = np.random.default_rng(2).random((30, 40, 3)).astype(np.float32)
    assert np.array_equal(treated(colour, np.zeros((30, 40), np.float32)), colour)


@pytest.mark.parametrize("size", [(120, 120), (60, 60), (90, 90), (30, 30), (40, 40), (240, 240)])
def test_depth_may_be_larger_or_smaller_than_colour(size):
    big = slanted_edge()
    colour, _, truth = scene(big, NEAR, FAR, 0.05, 0.85)
    small = np.asarray(Image.fromarray(np.where(big, 0.05, 0.85).astype(np.float32)).resize(size, Image.NEAREST))
    out = treated(colour, small, 2 if size[0] >= 60 else 3, max(1, size[0] // 60))
    assert out.shape == colour.shape and np.isfinite(out).all()
    assert worst(out, truth) < (8 if size[0] >= 60 else 16)


def test_fit_reports_both_sides_inside_a_pixel():
    v = np.zeros((4, 4), np.float32)
    v[0, 0] = 1
    mean, low, high = edges.fit(v, (2, 2))
    assert (mean[0, 0], low[0, 0], high[0, 0]) == (0.25, 0, 1) and high[1, 1] == 0


DOF = {"focus": 100.0, "fstop": 1.4, "lens_mm": 50, "sensor_mm": 36, "unit_scale": 1.0}


def test_blurred_near_things_carry_their_thin_haze_with_them():
    z = np.full((120, 400), 500, np.float32)
    z[:, :200] = 1
    veil = np.where(z < 10, 0.0, 0.8).astype(np.float32)
    out, cover = edges.spread_blurred(veil, z, DOF)
    row = out[60]
    assert row[0] < 0.02 and row[-1] == pytest.approx(0.8, abs=0.01)
    assert (np.diff(row) >= -1e-3).all() and 0.2 < row[200] < 0.6 and cover[60, 203] > 0.1
    assert np.abs(np.diff(row)).max() < 0.25                  # no hard step where the blur is


def test_a_blurred_near_rail_does_not_light_up():
    """Dark rail, bright misty water. Without the fix the soft rim of the rail turns pale."""
    z = np.full((200, 300), 800, np.float32)
    z[90:110] = 2.5
    sharp = np.where(z[..., None] < 10, NEAR, FAR).astype(np.float32)
    lens = 0.05 ** 2 / (1.4 * (100 - 0.05)) * 97.5 / 2.5 / 2 / 0.036 * 300
    colour = images.blur(sharp, lens * 0.55)
    veil = np.where(z < 10, 0.0, 0.8).astype(np.float32)
    truth = images.blur(np.where(z[..., None] < 10, sharp, sharp * 0.2 + AIR * 0.8), lens * 0.55)
    mean, soft = edges.spread_blurred(veil, z, DOF)
    fixed = edges.apply(colour, mean, veil, veil, np.broadcast_to(AIR, colour.shape), POWERS, 2, soft)
    assert worst(simple(colour, veil), truth) > 40
    assert worst(fixed, truth) < 14


def test_no_focus_data_leaves_the_veil_alone():
    v = np.random.default_rng(3).random((20, 20)).astype(np.float32)
    assert edges.spread_blurred(v, v * 100 + 1, None)[0] is v
    sharp = edges.spread_blurred(v, np.full((20, 20), 100, np.float32), DOF)
    assert sharp[0] is v and not sharp[1].any()
