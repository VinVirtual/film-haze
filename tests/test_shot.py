"""Files in, files out: matching, resuming, memory and never touching a source."""
import hashlib
import json
import os

import numpy as np
import pytest
from conftest import make_look, write_exr
from PIL import Image

from engine import cli, frames, look, pictures, shot


def sums(folder):
    return {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(folder.iterdir()) if p.is_file()}


def go(colour, depth, out, *more):
    return cli.main(["run", str(colour), str(depth), "--out", str(out), "--workers", "2", *more])


def test_a_whole_run_and_the_sources_stay_as_they_were(small_shot):
    colour, depth, out = small_shot
    before = sums(colour), sums(depth)
    assert go(colour, depth, out) == 0
    assert (sums(colour), sums(depth)) == before
    made = [p.name for p in sorted(out.glob("*.png"))]
    assert made == [f"shot_{n:04d}.png" for n in range(1, 5)]
    assert Image.open(out / made[0]).size == (64, 36)


def test_same_pixels_whatever_the_number_of_workers(small_shot, tmp_path):
    colour, depth, out = small_shot
    assert go(colour, depth, out) == 0
    assert cli.main(["run", str(colour), str(depth), "--out", str(tmp_path / "b"), "--workers", "1"]) == 0
    assert sums(out) == sums(tmp_path / "b")


def test_a_stopped_run_carries_on(small_shot, capsys):
    colour, depth, out = small_shot
    assert go(colour, depth, out) == 0
    first = sums(out)
    (out / "shot_0003.png").unlink()
    kept = (out / "shot_0001.png").stat().st_mtime_ns
    capsys.readouterr()
    assert go(colour, depth, out) == 0
    assert "1 new, 3 kept" in capsys.readouterr().out
    assert sums(out) == first and (out / "shot_0001.png").stat().st_mtime_ns == kept


def test_a_new_look_or_a_new_source_redoes_frames(small_shot, capsys):
    colour, depth, out = small_shot
    go(colour, depth, out, "--look", "none")
    capsys.readouterr()
    go(colour, depth, out, "--look", "thick-fog")
    assert "4 new, 0 kept" in capsys.readouterr().out
    Image.new("RGB", (64, 36), (9, 9, 9)).save(colour / "shot_0002.png")
    go(colour, depth, out, "--look", "thick-fog", "--set", "haze.colour=#888888")
    capsys.readouterr()
    go(colour, depth, out, "--look", "thick-fog", "--set", "haze.colour=#888888")
    assert "0 new, 4 kept" in capsys.readouterr().out


def test_the_empty_look_returns_the_very_same_pixels(small_shot):
    colour, depth, out = small_shot
    assert go(colour, depth, out, "--look", "none") == 0
    for n in range(1, 5):
        name = f"shot_{n:04d}.png"
        assert np.array_equal(np.asarray(Image.open(out / name)), np.asarray(Image.open(colour / name)))


@pytest.mark.parametrize("where", ["colour", "depth"])
def test_output_may_not_be_a_source_folder(small_shot, where, capsys, tmp_path):
    colour, depth, _ = small_shot
    link = tmp_path / "link"
    link.symlink_to(tmp_path / where)
    for out in (tmp_path / where, link, tmp_path / "x" / ".." / where):
        assert go(colour, depth, out) == 1
        assert "never overwritten" in capsys.readouterr().err


def test_strange_files_and_links_in_the_output_are_not_overwritten(small_shot, capsys):
    colour, depth, out = small_shot
    out.mkdir()
    (out / "shot_0002.png").write_bytes(b"mine")
    assert go(colour, depth, out) == 1 and "did not make" in capsys.readouterr().err
    assert (out / "shot_0002.png").read_bytes() == b"mine"
    (out / "shot_0002.png").unlink()
    (out / "shot_0002.png").symlink_to(colour / "shot_0002.png")
    assert go(colour, depth, out) == 1 and "link" in capsys.readouterr().err


def test_missing_and_doubled_frames_are_named(small_shot, capsys):
    colour, depth, out = small_shot
    (depth / "depth_0002.exr").unlink()
    assert go(colour, depth, out) == 1 and "no depth frame: 2" in capsys.readouterr().err
    assert go(colour, depth, out, "--frames", "3-4") == 0
    (colour / "again_3.png").write_bytes(b"")
    assert go(colour, depth, out) == 1 and "two files for frame 3" in capsys.readouterr().err


def test_different_shapes_and_damaged_files_are_refused(small_shot, capsys, tmp_path):
    colour, depth, out = small_shot
    write_exr(depth / "depth_0001.exr", {"ViewLayer.Depth.Z": np.ones((36, 36)) * 50})
    assert go(colour, depth, out) == 1 and "shapes differ" in capsys.readouterr().err
    (depth / "depth_0001.exr").write_bytes(b"not an exr")
    assert go(colour, depth, tmp_path / "o2") == 1 and "cannot read" in capsys.readouterr().err


def test_automatic_colour_comes_from_the_sky_and_is_one_for_the_shot(small_shot):
    colour, depth, out = small_shot
    assert go(colour, depth, out) == 0
    used = json.loads((out / shot.STATE / "used.json").read_text())["settled"]
    assert used["colour_from"] == "sky" and used["colour"][2] > used["colour"][0]
    assert used["visibility"] == pytest.approx(used["scene_depth"] * look.load("morning-mist")["haze"]["reach"])


def test_steady_haze_does_not_flicker(small_shot):
    colour, depth, out = small_shot
    assert go(colour, depth, out, "--set", "grain.amount=0") == 0
    corner = [np.asarray(Image.open(out / f"shot_{n:04d}.png"), float)[2:8, 45:60].mean() for n in range(1, 5)]
    assert np.ptp(corner) < 0.3


def test_worker_count_respects_the_limit():
    assert shot.worker_count(4000, 900, 16) == 4
    assert shot.worker_count(4000, 100, 6) == 6 and shot.worker_count(4000, 100, 6, 2) == 2
    with pytest.raises(shot.ShotError, match="--memory"):
        shot.worker_count(500, 900, 16)


def test_a_worker_stays_within_its_estimate(small_shot):
    colour, depth, out = small_shot
    big, bigz = out.parent / "big", out.parent / "bigz"
    big.mkdir()
    bigz.mkdir()
    rng = np.random.default_rng(1)
    Image.fromarray(rng.integers(0, 255, (540, 960, 3), np.uint8)).save(big / "f1.png")
    np.save(bigz / "d1.npy", rng.uniform(1, 900, (1080, 1920)).astype(np.float32))
    cam = json.loads((depth / "camera.json").read_text())["frames"]["1"]
    job = {"camera": {"frames": {1: {**cam, "dof": {"focus": 200, "fstop": 1.4, "lens_mm": 50, "sensor_mm": 36}}},
                      "sun": [0, 1, 0]},
           "lens": {}, "depth_kind": "z", "depth_scale": 1, "depth_range": None, "bits": 8}
    r = shot.run(job, look.load("golden-hour"), [(1, str(big / "f1.png"), str(bigz / "d1.npy"))], str(out), say=lambda _: 0)
    assert r["peak_mb"] < r["estimate_mb"]                  # noise everywhere: the worst case for the edge step


@pytest.mark.parametrize("bad", [{"frames": {}}, {"frames": {"1": {}}}, [], {"frames": {"x": {}}}])
def test_a_bad_camera_file_is_refused(tmp_path, bad):
    p = tmp_path / "camera.json"
    p.write_text(json.dumps(bad))
    with pytest.raises(shot.ShotError, match="camera file"):
        shot.load_camera(str(p), str(tmp_path))


# ---------------------------------------------------------------- reading
def test_exr_channels_are_found_and_alpha_becomes_sky(tmp_path):
    z = np.full((8, 8), 5, np.float32)
    alpha = np.ones((8, 8), np.float32)
    alpha[:4] = 0.25
    write_exr(tmp_path / "d1.exr", {"ViewLayer.Depth.Z": z, "ViewLayer.Combined.A": alpha, "ViewLayer.Position.Z": z * 2})
    d = frames.read_depth(str(tmp_path / "d1.exr"), scale=2)
    assert (d.depth == 10).all() and d.sky[0, 0] == 0.75 and d.sky[7, 7] == 0 and (d.world_z == 20).all()
    write_exr(tmp_path / "d2.exr", {"Z": z})
    assert frames.read_depth(str(tmp_path / "d2.exr")).sky is None
    write_exr(tmp_path / "d3.exr", {"ViewLayer.Position.Z": z})
    with pytest.raises(frames.FrameError, match="no depth channel"):
        frames.read_depth(str(tmp_path / "d3.exr"))


def test_sixteen_bit_pictures_keep_their_sixteen_bits(tmp_path):
    ramp = np.linspace(20000, 20400, 64).astype(np.uint16)[None, :, None].repeat(16, 0).repeat(3, 2)
    path = str(tmp_path / "f1.png")
    frames.write_picture(path, ramp)
    back, kind = frames.read_colour(path)
    assert kind == "code16" and np.array_equal(np.rint(back * 65535), ramp)


def test_png_depth_needs_a_range_and_sixteen_bits(tmp_path):
    grey = np.linspace(0, 65535, 64).astype(np.uint16)[None].repeat(16, 0)
    Image.fromarray(grey).save(tmp_path / "d1.png")
    with pytest.raises(frames.FrameError, match="--depth-range"):
        frames.read_depth(str(tmp_path / "d1.png"))
    d = frames.read_depth(str(tmp_path / "d1.png"), near_far=(100, 0)).depth
    assert d[0, 0] == pytest.approx(100) and d[0, -1] == pytest.approx(0, abs=1e-3)
    Image.new("L", (8, 8)).save(tmp_path / "d2.png")
    with pytest.raises(frames.FrameError, match="8-bit"):
        frames.read_depth(str(tmp_path / "d2.png"), near_far=(0, 1))


def test_numpy_files_with_code_inside_are_refused(tmp_path):
    np.save(tmp_path / "d1.npy", np.array([{"a": 1}], dtype=object), allow_pickle=True)
    with pytest.raises(frames.FrameError):
        frames.read_depth(str(tmp_path / "d1.npy"))


# ---------------------------------------------------------------- pictures
def test_split_picture_keeps_each_side():
    a, b = Image.new("RGB", (200, 100), (10, 10, 10)), Image.new("RGB", (200, 100), (200, 200, 200))
    out = pictures.split_picture(a, b, 0.25, labels=None)
    assert out.getpixel((20, 50)) == (10, 10, 10) and out.getpixel((120, 50)) == (200, 200, 200)
    assert 0.1 < min(pictures.wipe_at(i, 50) for i in range(50)) and pictures.wipe_at(0, 50) == 0.5


def test_compare_sheet_and_video_from_the_command_line(small_shot, tmp_path):
    colour, depth, out = small_shot
    assert go(colour, depth, out) == 0
    before = sums(colour)
    for name in ("still.png", "split.mp4"):
        assert cli.main(["compare", str(colour), str(out), "--out", str(tmp_path / name)]) == 0
    assert cli.main(["compare", str(colour), str(out), "--crop", "0,0,20,20", "--out", str(tmp_path / "c.png")]) == 0
    assert cli.main(["sheet", str(out), "--out", str(tmp_path / "sheet.png")]) == 0
    assert cli.main(["video", str(out), "--out", str(tmp_path / "v.mp4")]) == 0
    assert all(os.path.getsize(tmp_path / n) > 500 for n in ("still.png", "split.mp4", "c.png", "sheet.png", "v.mp4"))
    assert cli.main(["compare", str(colour), str(out), "--out", str(colour / "shot_0001.png")]) == 1
    assert sums(colour) == before


@pytest.mark.parametrize("extra", [["--memory", "10"], ["--fov", "0"], ["--frames", "x"], ["--look", "nope"],
                                   ["--set", "haze.strength=7"]])
def test_bad_options_end_with_a_message_and_no_files(small_shot, extra, capsys):
    colour, depth, out = small_shot
    assert go(colour, depth, out, *extra) == 1
    assert capsys.readouterr().err.startswith("film-haze: ") and not out.exists()
