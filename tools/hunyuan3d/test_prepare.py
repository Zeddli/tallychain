"""Tests for tools/hunyuan3d/prepare.py - crop/trim/pad logic only (no network).

Runs in .venv (cv2/numpy available); skips the PIL-dependent parts if pillow
is not installed there. Run: .venv/bin/pytest -q tools/hunyuan3d/test_prepare.py
"""

import importlib.util
from pathlib import Path

import numpy as np
import pytest

pytest.importorskip("PIL")
from PIL import Image  # noqa: E402

HERE = Path(__file__).resolve().parent

_spec = importlib.util.spec_from_file_location("hunyuan3d_prepare", HERE / "prepare.py")
prepare = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(prepare)

RED = (200, 30, 30)
WHITE = (255, 255, 255)


def make_image() -> Image.Image:
    """200x150 white image with a red 60x60 square at (60, 40)-(120, 100)."""
    arr = np.full((150, 200, 3), 255, dtype=np.uint8)
    arr[40:100, 60:120] = RED
    return Image.fromarray(arr)


def test_crop_pads_to_square():
    out = prepare.prepare_crop(make_image(), box=(40, 20, 100, 80), trim=False, size=256)
    assert out.size == (256, 256)
    a = np.asarray(out)
    # the red square sits inside the crop, so the centre must be red
    assert tuple(a[128, 128]) == RED
    # padding corners stay white
    assert tuple(a[0, 0]) == WHITE
    assert tuple(a[255, 255]) == WHITE


def test_trim_white_removes_margins_exactly():
    out = prepare.trim_white(make_image(), tol=16, margin=0)
    assert out.size == (60, 60)  # exactly the red square's bounding box
    assert tuple(np.asarray(out)[0, 0]) == RED


def test_trim_white_keeps_margin():
    out = prepare.trim_white(make_image(), tol=16, margin=4)
    assert out.size == (68, 68)  # square + 4 px margin on each side


def test_prepare_crop_trims_then_pads():
    out = prepare.prepare_crop(make_image(), box=None, trim=True, size=128)
    assert out.size == (128, 128)
    a = np.asarray(out)
    # content centred after trim+pad: red near centre, white at corners
    assert tuple(a[64, 64]) == RED
    assert tuple(a[2, 2]) == WHITE


def test_crop_box_out_of_bounds_raises():
    with pytest.raises(ValueError):
        prepare.prepare_crop(make_image(), box=(150, 100, 100, 100))


def test_crop_box_degenerate_raises():
    with pytest.raises(ValueError):
        prepare.prepare_crop(make_image(), box=(0, 0, 0, 50))
