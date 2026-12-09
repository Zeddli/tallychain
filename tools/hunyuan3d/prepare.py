"""Crop, pad and upscale prop photos for Hunyuan3D 2.1.

Reads crop boxes from crops.json, cuts each prop out of its source photo
(tools/hunyuan3d/inputs/), trims near-white margins, pads the crop to a
square on a plain white background and upscales it to 1024x1024 (Lanczos).
Output goes to tools/hunyuan3d/prepared/<name>.png.

Usage (from the repo root):
    .venv3d/bin/python -m tools.hunyuan3d.prepare [--only rack,trolley,carton] [--size 1024]

This is offline, local-only work (pillow + numpy) - no network calls.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

try:
    from PIL import Image
except ImportError:  # allow importing this module without pillow (tests skip)
    Image = None  # type: ignore[assignment]

HERE = Path(__file__).resolve().parent
INPUT_DIR = HERE / "inputs"
PREPARED_DIR = HERE / "prepared"
CROPS_FILE = HERE / "crops.json"
DEFAULT_SIZE = 1024
WHITE = (255, 255, 255)


def load_crops(path: Path | None = None) -> dict:
    with open(path or CROPS_FILE) as f:
        return json.load(f)


def trim_white(img, tol: int = 16, margin: int = 8):
    """Trim near-white margins, keeping `margin` px of padding around content.

    Background photos are taken on a white floor, so this tightens up
    hand-drawn crop boxes without touching the prop itself.
    """
    import numpy as np

    arr = np.asarray(img.convert("RGB")).astype(int)
    # distance of each pixel from pure white (0 = white, 765 = black)
    dist = 255 * 3 - arr.sum(axis=2)
    rows = np.where(dist.max(axis=1) > tol)[0]
    cols = np.where(dist.max(axis=0) > tol)[0]
    if rows.size == 0 or cols.size == 0:
        return img  # nothing but background; leave as-is
    top = max(0, int(rows[0]) - margin)
    bottom = min(arr.shape[0], int(rows[-1]) + 1 + margin)
    left = max(0, int(cols[0]) - margin)
    right = min(arr.shape[1], int(cols[-1]) + 1 + margin)
    return img.crop((left, top, right, bottom))


def pad_square(img, bg=WHITE):
    """Center the image on a square white canvas."""
    w, h = img.size
    side = max(w, h)
    canvas = Image.new("RGB", (side, side), bg)
    canvas.paste(img, ((side - w) // 2, (side - h) // 2))
    return canvas


def prepare_crop(img, box=None, trim: bool = True, size: int = DEFAULT_SIZE):
    """Full crop -> (trim) -> pad-to-square -> upscale pipeline for one crop.

    img: PIL.Image (RGB)
    box: (x, y, w, h) crop in pixels, or None for the whole image
    trim: trim near-white margins after cropping
    size: output side length (Lanczos resize)
    """
    if box is not None:
        x, y, w, h = box
        if w <= 0 or h <= 0:
            raise ValueError(f"crop box must have positive size, got {box}")
        img_w, img_h = img.size
        if x < 0 or y < 0 or x + w > img_w or y + h > img_h:
            raise ValueError(
                f"crop box {box} does not fit in image of size {img_w}x{img_h}"
            )
        img = img.crop((x, y, x + w, y + h))
    if trim:
        img = trim_white(img)
    img = pad_square(img)
    if img.size[0] != size:
        img = img.resize((size, size), Image.LANCZOS)
    return img


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument(
        "--only",
        default="",
        help="comma-separated crop names to prepare (default: all in crops.json)",
    )
    ap.add_argument(
        "--size",
        type=int,
        default=DEFAULT_SIZE,
        help=f"output side length in pixels (default {DEFAULT_SIZE})",
    )
    args = ap.parse_args()

    crops = load_crops()["crops"]
    names = [n.strip() for n in args.only.split(",") if n.strip()] or list(crops)
    unknown = [n for n in names if n not in crops]
    if unknown:
        raise SystemExit(f"unknown crop name(s) in crops.json: {', '.join(unknown)}")

    PREPARED_DIR.mkdir(parents=True, exist_ok=True)
    for name in names:
        spec = crops[name]
        src = INPUT_DIR / spec["image"]
        if not src.exists():
            print(f"[skip] {name}: source photo missing: {src}")
            continue
        img = Image.open(src).convert("RGB")
        out = prepare_crop(img, box=spec.get("box"), size=args.size)
        dest = PREPARED_DIR / f"{name}.png"
        out.save(dest)
        print(f"[ok] {name}: {spec['image']} box={spec.get('box')} -> {dest}")


if __name__ == "__main__":
    main()
