"""Generate a small SYNTHETIC sample dataset so ml/ can be tried end-to-end
without a camera.

Usage:
  python -m ml.make_sample --out ml/sample --count 40

Each image (960x540) is a grey floor with brown carton squares (ArUco
stickers, ids 100-129) and a dark trolley rectangle (sticker id 10) at random
positions, with mild blur/noise/brightness jitter. Everything is clearly
named synthetic_* so no one mistakes it for real footage. The carton square
side is exactly marker side * ml.autolabel.DEFAULT_CARTON_SCALE so the
auto-label boxes roughly match the drawn objects.

Output is committed to ml/sample/ (kept small: JPEG quality 80, < 4 MB).
"""

import argparse
import random
from pathlib import Path

import cv2
import numpy as np

from ml.autolabel import DEFAULT_CARTON_SCALE, DEFAULT_TROLLEY_SCALE

W, H = 960, 540
FLOOR_GREY = 150
CARTON_BROWN = (40, 90, 140)      # BGR
CARTON_EDGE = (25, 55, 90)
TROLLEY_DARK = (45, 45, 45)
CARTON_MARKER_PX = 26             # sticker side on a carton
TROLLEY_MARKER_PX = 34            # sticker side on the trolley
CARTON_SIDE_PX = int(CARTON_MARKER_PX * DEFAULT_CARTON_SCALE)   # 78
TROLLEY_W_PX = int(TROLLEY_MARKER_PX * DEFAULT_TROLLEY_SCALE)   # 136
TROLLEY_H_PX = 110
JPEG_QUALITY = 80

_DICT = None


def _dictionary():
    global _DICT
    if _DICT is None:
        _DICT = cv2.aruco.getPredefinedDictionary(cv2.aruco.DICT_4X4_250)
    return _DICT


def _paste(img: np.ndarray, patch: np.ndarray, x: int, y: int) -> None:
    h, w = patch.shape[:2]
    img[y:y + h, x:x + w] = patch


def _carton(rng: random.Random) -> np.ndarray:
    """Brown square with a black-framed ArUco sticker in the middle."""
    side = CARTON_SIDE_PX + rng.randint(-4, 4)
    tile = np.full((side, side, 3), CARTON_BROWN, dtype=np.uint8)
    cv2.rectangle(tile, (0, 0), (side - 1, side - 1), CARTON_EDGE, 3)
    marker_px = max(8, int(CARTON_MARKER_PX * side / CARTON_SIDE_PX))
    mid = rng.randint(100, 129)
    marker = cv2.aruco.generateImageMarker(_dictionary(), mid, marker_px)
    sticker = cv2.copyMakeBorder(marker, 3, 3, 3, 3, cv2.BORDER_CONSTANT, value=255)
    oy = (side - sticker.shape[0]) // 2
    ox = (side - sticker.shape[1]) // 2
    _paste(tile, cv2.cvtColor(sticker, cv2.COLOR_GRAY2BGR), ox, oy)
    return tile


def _trolley() -> np.ndarray:
    """Dark rectangle (handle drawn on) with ArUco sticker id 10."""
    tile = np.full((TROLLEY_H_PX, TROLLEY_W_PX, 3), TROLLEY_DARK, dtype=np.uint8)
    cv2.line(tile, (0, 10), (TROLLEY_W_PX, 10), (110, 110, 110), 4)  # handle bar
    marker = cv2.aruco.generateImageMarker(_dictionary(), 10, TROLLEY_MARKER_PX)
    sticker = cv2.copyMakeBorder(marker, 3, 3, 3, 3, cv2.BORDER_CONSTANT, value=255)
    oy = (TROLLEY_H_PX - sticker.shape[0]) // 2 + 8
    ox = (TROLLEY_W_PX - sticker.shape[1]) // 2
    _paste(tile, cv2.cvtColor(sticker, cv2.COLOR_GRAY2BGR), ox, oy)
    return tile


def render_scene(seed: int) -> np.ndarray:
    """One synthetic frame; deterministic for a given seed."""
    rng = random.Random(seed)
    img = np.full((H, W, 3), FLOOR_GREY, dtype=np.uint8)
    img[::4, ::] = np.clip(img[::4, ::].astype(np.int16) - 6, 0, 255).astype(np.uint8)

    placed: list[tuple[int, int, int, int]] = []

    def place(w: int, h: int, tries: int = 60) -> tuple[int, int] | None:
        for _ in range(tries):
            x = rng.randint(0, W - w - 1)
            y = rng.randint(0, H - h - 1)
            if all(x + w + 10 < px or px + pw + 10 < x or
                   y + h + 10 < py or py + ph + 10 < y
                   for px, py, pw, ph in placed):
                placed.append((x, y, w, h))
                return x, y
        return None

    n_cartons = rng.randint(2, 5)
    for _ in range(n_cartons):
        tile = _carton(rng)
        pos = place(tile.shape[1], tile.shape[0])
        if pos:
            _paste(img, tile, pos[0], pos[1])
    trolley = _trolley()
    pos = place(trolley.shape[1], trolley.shape[0])
    if pos:
        _paste(img, trolley, pos[0], pos[1])

    # mild blur, brightness jitter and sensor noise
    img = cv2.GaussianBlur(img, (5, 5), 0)
    gain = rng.uniform(0.85, 1.15)
    img = np.clip(img.astype(np.float32) * gain, 0, 255).astype(np.uint8)
    noise = np.random.default_rng(seed).normal(0, 6, img.shape).astype(np.int16)
    img = np.clip(img.astype(np.int16) + noise, 0, 255).astype(np.uint8)
    return img


def make_sample(out: Path, count: int = 40) -> list[Path]:
    out.mkdir(parents=True, exist_ok=True)
    paths = []
    for i in range(count):
        img = render_scene(seed=i)
        path = out / f"synthetic_{i:03d}.jpg"
        cv2.imwrite(str(path), img, [cv2.IMWRITE_JPEG_QUALITY, JPEG_QUALITY])
        paths.append(path)
    print(f"wrote {len(paths)} synthetic frames -> {out}")
    return paths


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--out", default="ml/sample")
    ap.add_argument("--count", type=int, default=40)
    args = ap.parse_args(argv)
    make_sample(Path(args.out), count=args.count)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
