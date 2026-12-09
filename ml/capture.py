"""Frame capture for the YOLO self-labelling pipeline.

Usage:
  python -m ml.capture --source http://<esp32-s3-ip>:81/stream \
      --out ml/data/raw --every 0.5 --minutes 5
  python -m ml.capture --source 0 --out ml/data/raw --every 0.5 --minutes 2

Saves JPEG frames from an MJPEG HTTP stream (ESP32-S3, IP Webcam, ...) or a
local webcam index into --out. Frames are sampled at a fixed interval and
near-duplicates (mean abs pixel diff below --diff-thresh) are skipped so a
static camera does not produce 600 copies of the same shelf.
"""

import argparse
import time
from pathlib import Path

import cv2
import numpy as np

DIFF_DOWNSCALE_W = 320  # width used when comparing frames for duplicates


def _grey_small(frame) -> np.ndarray:
    small = cv2.resize(frame, (DIFF_DOWNSCALE_W, int(frame.shape[0] * DIFF_DOWNSCALE_W / frame.shape[1])))
    return cv2.cvtColor(small, cv2.COLOR_BGR2GRAY).astype(np.int16)


def parse_source(source: str):
    """'0' -> webcam index 0, anything else stays a URL/path string."""
    try:
        return int(source)
    except ValueError:
        return source


def capture(source, out: Path, every: float = 0.5, minutes: float = 5.0,
            diff_thresh: float = 6.0) -> list[Path]:
    """Sample frames every `every` seconds for `minutes` minutes (<=0 = until
    Ctrl-C), skipping near-duplicates. Returns the saved file paths."""
    out.mkdir(parents=True, exist_ok=True)
    cap = cv2.VideoCapture(source)
    if not cap.isOpened():
        raise SystemExit(f"cannot open source: {source!r}")

    saved: list[Path] = []
    last_small: np.ndarray | None = None
    deadline = time.monotonic() + minutes * 60 if minutes > 0 else None
    n_seen = n_dup = 0
    print(f"capturing from {source!r} -> {out} (every {every}s, "
          f"{'until Ctrl-C' if minutes <= 0 else f'{minutes} min'})")

    try:
        while deadline is None or time.monotonic() < deadline:
            ok, frame = cap.read()
            if not ok or frame is None:
                print("  frame read failed, retrying...")
                time.sleep(0.5)
                continue
            n_seen += 1
            small = _grey_small(frame)
            if last_small is not None:
                diff = float(np.abs(small - last_small).mean())
                if diff < diff_thresh:
                    n_dup += 1
                    time.sleep(every)
                    continue
            last_small = small
            path = out / f"frame_{len(saved):06d}.jpg"
            cv2.imwrite(str(path), frame, [cv2.IMWRITE_JPEG_QUALITY, 92])
            saved.append(path)
            print(f"  saved {path.name} ({len(saved)} total, {n_dup} dups skipped)")
            time.sleep(every)
    except KeyboardInterrupt:
        pass
    finally:
        cap.release()

    print(f"done: {len(saved)} frames saved, {n_seen - len(saved)} skipped")
    return saved


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--source", required=True,
                    help="MJPEG stream URL or webcam index (e.g. 0)")
    ap.add_argument("--out", default="ml/data/raw", help="output dir for JPEGs")
    ap.add_argument("--every", type=float, default=0.5,
                    help="seconds between saved frames (default 0.5)")
    ap.add_argument("--minutes", type=float, default=5.0,
                    help="stop after N minutes (<=0 = run until Ctrl-C)")
    ap.add_argument("--diff-thresh", type=float, default=6.0,
                    help="mean abs grey diff below which a frame is a duplicate")
    args = ap.parse_args(argv)
    capture(parse_source(args.source), Path(args.out),
            every=args.every, minutes=args.minutes, diff_thresh=args.diff_thresh)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
