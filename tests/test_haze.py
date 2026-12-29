"""How much haze falls where."""
import numpy as np
import pytest
from conftest import H, W, make_look

from engine import haze


def level(distance, look, fixed, up=0.0, camera_z=5.0):
    d = np.asarray(distance, np.float32)
    return 1 - np.exp(-haze.optical_depth(d, np.full_like(d, up), camera_z, look, fixed))


def test_haze_only_grows_with_distance(fixed):
    v = level(np.linspace(0, 5000, 400), make_look(haze={"strength": 1}), fixed)
    assert v[0] == 0 and (np.diff(v) >= 0).all() and v[-1] > 0.99


def test_visibility_is_where_two_percent_of_contrast_is_left(fixed):
    assert level([1000], make_look(haze={"strength": 1}), fixed)[0] == pytest.approx(0.98, abs=1e-3)


def test_light_through_two_stretches_multiplies(fixed):
    clear = 1 - level([100, 200, 300], make_look(haze={"strength": 1}), fixed)
    assert clear[2] == pytest.approx(clear[0] * clear[1], rel=1e-4)


def test_more_strength_means_more_haze(fixed):
    v = [level([300], make_look(haze={"strength": s}), fixed)[0] for s in (0, 0.25, 0.5, 1)]
    assert v[0] == 0 and v == sorted(v) and len(set(v)) == 4


def test_start_keeps_the_near_air_clear(fixed):
    v = level([10, 49, 200], make_look(haze={"strength": 1, "start": 50}), fixed)
    assert v[0] == v[1] == 0 and v[2] > 0


def test_height_sum_matches_adding_it_up_step_by_step(fixed):
    look = make_look(haze={"strength": 1}, height={"amount": 1})
    for up in (-0.02, 0.0, 0.3, 0.9):
        steps = (np.arange(20000) + 0.5) * 200 / 20000
        by_hand = (3.912 / 1000 * np.exp(-(5 + up * steps) / 100)).sum() * 200 / 20000
        exact = haze.optical_depth(np.array([200.0]), np.array([up]), 5.0, look, fixed)[0]
        assert exact == pytest.approx(by_hand, rel=2e-3)


def test_looking_up_meets_less_haze_than_looking_along_the_ground(fixed):
    look = make_look(haze={"strength": 1}, height={"amount": 1})
    assert level([500], look, fixed, up=0.6)[0] < level([500], look, fixed, up=0)[0] * 0.6


def test_height_far_below_the_base_stays_finite(fixed):
    look = make_look(haze={"strength": 1}, height={"amount": 1})
    assert np.isfinite(level([1e6], look, fixed, up=-1.0, camera_z=-1e5)).all()


@pytest.mark.parametrize("nothing", [np.inf, np.nan, 1e10, 0.0, -1.0])
def test_every_way_of_writing_no_depth_counts_as_sky(nothing, cam, fixed):
    look = make_look(haze={"strength": 1}, sky={"amount": 0.5})
    dirs, length = haze.rays(cam, W, H)
    depth = np.full((H, W), nothing, np.float32)
    v = haze.veil(depth, None, dirs, length, 5.0, look, fixed)
    assert np.isfinite(v).all() and v.max() <= 0.5


def test_sky_haze_sits_at_the_horizon_and_fades_upward(cam, fixed):
    dirs, _ = haze.rays(cam, W, H)
    v = haze.sky_veil(dirs, make_look(haze={"strength": 1}, sky={"amount": 0.8}))[:, W // 2]
    assert v[H // 2] == pytest.approx(0.8, abs=0.05) and (np.diff(v[:H // 2]) > 0).all() and v[0] < 0.3


def test_soft_sky_mask_blends_the_two(cam, fixed):
    look = make_look(haze={"strength": 1}, sky={"amount": 0})
    dirs, length = haze.rays(cam, W, H)
    depth = np.full((H, W), 500, np.float32)
    full = haze.veil(depth, np.zeros_like(depth), dirs, length, 5.0, look, fixed)
    half = haze.veil(depth, np.full_like(depth, 0.5), dirs, length, 5.0, look, fixed)
    assert np.allclose(half, full / 2, atol=1e-5)


def test_limit_caps_solid_things(cam, fixed):
    look = make_look(haze={"strength": 1, "limit": 0.7})
    dirs, length = haze.rays(cam, W, H)
    v = haze.veil(np.full((H, W), 1e6, np.float32), None, dirs, length, 5.0, look, fixed)
    assert v.max() == pytest.approx(0.7)


def test_z_depth_is_stretched_toward_the_corners(cam, fixed):
    look = make_look(haze={"strength": 1})
    dirs, length = haze.rays(cam, W, H)
    depth = np.full((H, W), 200, np.float32)
    z = haze.veil(depth, None, dirs, length, 5.0, look, fixed, "z")
    ray = haze.veil(depth, None, dirs, length, 5.0, look, fixed, "distance")
    assert z[0, 0] > z[H // 2, W // 2] * 1.05 and np.ptp(ray) < 1e-5


def test_world_height_pass_gives_the_same_as_the_camera(cam, fixed):
    look = make_look(haze={"strength": 1}, height={"amount": 1})
    dirs, length = haze.rays(cam, W, H)
    depth = np.full((H, W), 200, np.float32)
    world_z = 5 + dirs[..., 2] * depth * length
    a = haze.veil(depth, None, dirs, length, 5.0, look, fixed)
    b = haze.veil(depth, None, dirs, length, 5.0, look, fixed, "z", world_z)
    assert np.allclose(a, b, atol=1e-4)


def test_rays_are_unit_length_and_point_where_the_camera_does(cam):
    dirs, length = haze.rays(cam, W, H)
    assert np.allclose(np.linalg.norm(dirs, axis=-1), 1, atol=1e-5) and length.min() >= 1
    assert dirs[H // 2, W // 2, 1] > 0.999 and dirs[0, 0, 2] > 0 and dirs[0, 0, 0] < 0
    tilted = haze.default_camera(W, H, pitch=20)
    assert haze.rays(tilted, W, H)[0][H // 2, W // 2, 2] == pytest.approx(np.sin(np.radians(20)), abs=0.02)


def test_haze_turns_toward_the_light_colour_only_near_the_light(cam, fixed):
    look = make_look(haze={"strength": 1}, light={"amount": 1, "colour": "#ff8030", "spread": 0.8})
    dirs, _ = haze.rays(cam, W, H)
    c = haze.haze_colour(dirs, look, {**fixed, "light": [0, 1, 0]})
    warmth = c[H // 2, :, 0] / c[H // 2, :, 2]
    assert warmth[W // 2] > 3 and warmth[0] < warmth[W // 2] / 2
    behind = haze.haze_colour(dirs, look, {**fixed, "light": [0, -1, 0]})
    assert np.allclose(behind, fixed["colour"], atol=0.02)


def test_red_light_carries_further_than_blue():
    p = haze.channel_powers(make_look(haze={"wavelength": 1}))
    assert p[0] < p[1] == 1 < p[2]
    assert (haze.channel_powers(make_look()) == 1).all()
