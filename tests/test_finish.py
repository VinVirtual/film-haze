"""Glow, lens, tone, grain and rounding."""
import numpy as np
import pytest
from conftest import make_look

from engine import finish, images


def grey(level=0.4, h=90, w=160):
    return np.full((h, w, 3), level, np.float32)


def test_srgb_round_trip():
    v = np.linspace(0, 1, 256, dtype=np.float32)
    assert np.allclose(images.to_srgb(images.to_linear(v)), v, atol=1e-4)


@pytest.mark.parametrize("sigma", [0.6, 2, 5, 12, 30])
def test_blur_keeps_flat_pictures_flat_right_to_the_border(sigma):
    assert np.allclose(images.blur(grey(0.37), sigma), 0.37, atol=1e-4)


@pytest.mark.parametrize("sigma", [2, 6, 14])
def test_blur_is_as_wide_as_asked(sigma):
    img = np.zeros((201, 201), np.float32)
    img[100, 100] = 1
    out = images.blur(img, sigma)
    d = np.arange(201) - 100
    assert out.sum() == pytest.approx(1, abs=0.01)
    assert np.sqrt((out.sum(0) * d ** 2).sum()) == pytest.approx(sigma, rel=0.08)


def test_glow_spreads_from_bright_areas_only():
    c = grey(0.05)
    look = make_look(glow={"amount": 1, "threshold": 0.7, "size": 0.05})
    assert np.array_equal(finish.glow(c, look), c)
    c[40:50, 75:85] = 1
    out = finish.glow(c, look)
    row = out[45, 85:120, 0]
    assert row[0] > 0.1 and (np.diff(row) <= 1e-4).all() and out[5, 5, 0] < 0.06


def test_split_leaves_the_middle_alone_and_moves_the_edge():
    c = np.zeros((270, 480, 3), np.float32)
    c[:, ::12] = 1
    out = finish.split(c, 4)
    mid, side = np.s_[130:140, 230:250], np.s_[130:140, 455:475]
    assert np.abs(out[mid] - c[mid]).max() < 0.02
    assert np.abs(out[side][..., 0] - out[side][..., 2]).max() > 0.2


def test_split_draws_no_coloured_frame():
    out = finish.split(grey(0.5), 4)
    assert np.allclose(out, 0.5, atol=1e-6)
    ramp = np.linspace(0.2, 0.8, 160, dtype=np.float32)[None, :, None].repeat(90, 0).repeat(3, 2)
    out = finish.split(ramp, 4)
    colour = np.abs(out[..., 0] - out[..., 2])
    assert colour[:, 0].max() <= colour[:, 1:8].max() + 0.002 and colour.max() < 0.01


def test_whole_finish_leaves_the_border_clean():
    look = make_look(glow={"amount": 1, "threshold": 0.3}, lens={"softness": 1, "split": 4})
    out = finish.finish(grey(0.5), look, 1)
    assert np.ptp(out, axis=(0, 1)).max() < 0.5 / 255


def test_softness_blurs_a_little_and_keeps_the_light():
    c = grey(0)
    c[:, 80:] = 1
    out = finish.soften(c, 1)
    assert 0.05 < out[45, 79, 0] < 0.5 and out[45, 70, 0] < 0.01 and out.mean() == pytest.approx(c.mean(), abs=0.002)


def test_roll_off_never_reverses_never_clips_and_spares_the_rest():
    x = np.linspace(0, 6, 2000, dtype=np.float32)
    y = finish.roll_off(x, 0.6)
    assert (np.diff(y) >= 0).all() and y.max() <= 1 and np.array_equal(y[x < 0.6], x[x < 0.6])
    assert finish.roll_off(np.array([1.5]), 0.6) < finish.roll_off(np.array([2.5]), 0.6)


@pytest.mark.parametrize("contrast", [-0.5, 0.2, 0.5])
def test_contrast_keeps_the_order_of_tones(contrast):
    ramp = np.linspace(0, 1, 500, dtype=np.float32)[None, :, None].repeat(3, 2)
    out = finish.tone(ramp, make_look(tone={"contrast": contrast}))[0, :, 0]
    assert (np.diff(out) >= -1e-6).all() and out[0] == pytest.approx(0) and out[-1] == pytest.approx(1, abs=1e-3)


GRAIN = {"amount": 0.05, "size": 1.3, "seed": 4}


def test_grain_is_the_same_every_time_and_new_in_every_frame():
    look, c = make_look(grain=GRAIN), grey(0.5)
    a, b, other = finish.grain(c, look, 7), finish.grain(c, look, 7), finish.grain(c, look, 8)
    assert np.array_equal(a, b) and not np.array_equal(a, other)


def test_grain_does_not_crawl():
    """If the pattern slid along, some shift of one frame would match the next."""
    look, c = make_look(grain={**GRAIN, "colour": 0}), grey(0.5)
    a, b = (finish.grain(c, look, n)[..., 0] - 0.5 for n in (1, 2))
    match = np.fft.ifft2(np.fft.fft2(a) * np.conj(np.fft.fft2(b))).real / (a.std() * b.std() * a.size)
    assert np.abs(match).max() < 0.08


def test_grain_does_not_flicker():
    look, c = make_look(grain=GRAIN), grey(0.5)
    made = [finish.grain(c, look, n) for n in range(12)]
    means, spread = [m.mean() for m in made], [m.std() for m in made]
    assert np.ptp(means) < 0.1 / 255 and np.ptp(spread) < 0.03 * np.mean(spread)


def test_grain_is_lighter_in_black_and_white_than_in_the_middle():
    look = make_look(grain=GRAIN)
    dark, mid = ((finish.grain(grey(v), look, 1) - v).std() for v in (0.0, 0.5))
    assert dark < mid * 0.5


def test_dither_breaks_up_bands_in_a_slow_sky():
    sky = np.linspace(0.50, 0.52, 800, dtype=np.float32)[None, :, None].repeat(64, 0).repeat(3, 2)

    def steps(pixels):
        smooth = pixels[..., 0].mean(0)
        smooth = np.convolve(smooth, np.ones(25) / 25, "valid")
        return np.abs(smooth - np.linspace(smooth[0], smooth[-1], smooth.size)).max()
    assert steps(finish.quantise(sky, 1, dither=False)) > 0.35
    assert steps(finish.quantise(sky, 1)) < 0.2


def test_quantise_depths():
    assert finish.quantise(grey(1.4), 1).max() == 255 and finish.quantise(grey(-1), 1).min() == 0
    wide = finish.quantise(grey(0.5), 1, bits=16, dither=False)
    assert wide.dtype == np.uint16 and wide[0, 0, 0] == 32768


def test_deband_smooths_steps_but_not_detail():
    ramp = np.linspace(0.4, 0.43, 320, dtype=np.float32)[None, :, None].repeat(90, 0).repeat(3, 2)
    stepped = np.rint(ramp * 255) / 255
    out = finish.deband(stepped, 1)
    assert np.abs(out - ramp)[:, 20:-20].max() < np.abs(stepped - ramp)[:, 20:-20].max() * 0.7
    detail = stepped.copy()
    detail[40:50, 100:110] += 0.1
    assert np.allclose(finish.deband(detail, 1)[42:48, 102:108], detail[42:48, 102:108])
