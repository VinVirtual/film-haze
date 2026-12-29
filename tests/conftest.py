import json
import os
import sys

import numpy as np
import pytest
from PIL import Image

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from engine import haze, look  # noqa: E402

W, H = 160, 90


@pytest.fixture
def cam():
    return haze.default_camera(W, H, fov=60, camera_height=5)


@pytest.fixture
def fixed():
    return {"visibility": 1000.0, "falloff": 100.0, "base": 0.0, "colour": [0.6, 0.65, 0.7], "light": None}


def make_look(**sections):
    """A look that does nothing but what the test asks for."""
    return look.resolve(sections)


def write_exr(path, channels):
    import OpenEXR
    header = {"compression": OpenEXR.ZIP_COMPRESSION, "type": OpenEXR.scanlineimage}
    OpenEXR.File(header, {k: v.astype(np.float32) for k, v in channels.items()}).write(str(path))


@pytest.fixture
def small_shot(tmp_path):
    """Four small colour frames with matching EXR depth, and a camera.json."""
    colour, depth = tmp_path / "colour", tmp_path / "depth"
    colour.mkdir()
    depth.mkdir()
    cam = haze.default_camera(64, 36, camera_height=5)
    for n in range(1, 5):
        pic = np.full((36, 64, 3), 40, np.uint8)
        pic[:15] = (150, 170, 200)
        pic[10:30, 10 + n:20 + n] = (160, 40, 30)
        Image.fromarray(pic).save(colour / f"shot_{n:04d}.png")
        z = np.full((36, 64), 300.0, np.float32)
        z[:15] = 1e10
        z[10:30, 10 + n:20 + n] = 20
        write_exr(depth / f"depth_{n:04d}.exr", {"ViewLayer.Depth.Z": z})
    meta = {"depth_kind": "z", "sun": [0, 1, 0.1], "frames": {str(n): cam for n in range(1, 5)}}
    (depth / "camera.json").write_text(json.dumps(meta))
    return colour, depth, tmp_path / "out"
