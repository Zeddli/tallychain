"""Auto-label captured frames with ArUco markers into Ultralytics YOLO format.

Usage:
  python -m ml.autolabel --raw ml/data/raw --out ml/data/yolo --val 0.2

Self-labelling idea: the same ArUco markers the live demo tracks (DICT_4X4_250,
detector setup imported read-only from vision/worker) also *label* the frames.
Marker id -> class:
  cartons  100-249 -> class 0 "carton"
  trolleys 10-12   -> class 1 "trolley"

The marker is only a sticker on the object, so the object box is derived from
the marker: a square centred on the marker with side = marker side * scale
(cartons: --carton-scale 3.0, trolleys: --trolley-scale 4.0), clipped to the
image. Labels are written as normalised xywh in the standard Ultralytics
layout (images/train, images/val, labels/train, labels/val, data.yaml) plus
drawn preview JPEGs in <out>/preview/. Frames with no markers are kept as
negatives (empty label files) up to 20% of the labelled count.

Honest limits: boxes are marker-derived approximations, not hand annotations;
the model sees the sticker pattern in nearly every positive frame, so train
with plenty of negative frames too and expect a domain-specific detector.
"""

import argparse
import random
import shutil
from pathlib import Path

import cv2

from vision.worker import detect, make_detector  # read-only import

CLASS_CARTON = 0
CLASS_TROLLEY = 1
CLASS_NAMES = {CLASS_CARTON: "carton", CLASS_TROLLEY: "trolley"}

CARTON_ID_LO = 100
CARTON_ID_HI = 249
TROLLEY_IDS = (10, 11, 12)

DEFAULT_CARTON_SCALE = 3.0
DEFAULT_TROLLEY_SCALE = 4.0
MAX_NEGATIVE_FRACTION = 0.2
PREVIEW_LIMIT = 12
SEED = 42


def marker_class(marker_id: int) -> int | None:
    """ArUco id -> YOLO class, or None if the id is not a carton/trolley."""
    if CARTON_ID_LO <= marker_id <= CARTON_ID_HI:
        return CLASS_CARTON
    if marker_id in TROLLEY_IDS:
        return CLASS_TROLLEY
    return None


def object_box(cx: float, cy: float, side: float, scale: float,
               img_w: int, img_h: int) -> tuple[int, int, int, int]:
    """Marker (centre, side px) -> object box (x0, y0, x1, y1) clipped."""
    half = side * scale / 2.0
    x0 = max(0, int(round(cx - half)))
    y0 = max(0, int(round(cy - half)))
    x1 = min(img_w - 1, int(round(cx + half)))
    y1 = min(img_h - 1, int(round(cy + half)))
    return x0, y0, x1, y1


def label_frame(path: Path, detector, carton_scale: float,
                trolley_scale: float) -> list[tuple[int, float, float, float, float]]:
    """One image -> normalised xywh YOLO lines [(class, nx, ny, nw, nh)]."""
    frame = cv2.imread(str(path))
    if frame is None:
        return []
    h, w = frame.shape[:2]
    lines: list[tuple[int, float, float, float, float]] = []
    for mid, cx, cy, side in detect(detector, frame):
        cls = marker_class(mid)
        if cls is None:
            continue
        scale = carton_scale if cls == CLASS_CARTON else trolley_scale
        x0, y0, x1, y1 = object_box(cx, cy, side, scale, w, h)
        if x1 <= x0 or y1 <= y0:
            continue
        lines.append((
            cls,
            (x0 + x1) / 2.0 / w,
            (y0 + y1) / 2.0 / h,
            (x1 - x0) / w,
            (y1 - y0) / h,
        ))
    return lines


def _draw_preview(path: Path, lines, out_path: Path, carton_scale: float,
                  trolley_scale: float) -> None:
    frame = cv2.imread(str(path))
    if frame is None:
        return
    h, w = frame.shape[:2]
    colors = {CLASS_CARTON: (60, 160, 60), CLASS_TROLLEY: (200, 90, 30)}
    for cls, nx, ny, nw, nh in lines:
        x0 = int((nx - nw / 2) * w)
        y0 = int((ny - nh / 2) * h)
        x1 = int((nx + nw / 2) * w)
        y1 = int((ny + nh / 2) * h)
        cv2.rectangle(frame, (x0, y0), (x1, y1), colors[cls], 2)
        cv2.putText(frame, CLASS_NAMES[cls], (x0, max(12, y0 - 5)),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.5, colors[cls], 1, cv2.LINE_AA)
    cv2.imwrite(str(out_path), frame)


def build_dataset(raw: Path, out: Path, val_frac: float = 0.2,
                  carton_scale: float = DEFAULT_CARTON_SCALE,
                  trolley_scale: float = DEFAULT_TROLLEY_SCALE,
                  max_negative_frac: float = MAX_NEGATIVE_FRACTION,
                  seed: int = SEED, preview_limit: int = PREVIEW_LIMIT,
                  detector=None) -> dict:
    """Label all JPEGs in raw/ into the Ultralytics layout under out/.

    Returns a summary dict with counts. Deterministic split (seeded shuffle).
    """
    detector = detector if detector is not None else make_detector()
    raw = Path(raw)
    out = Path(out)
    for sub in ("images/train", "images/val", "labels/train", "labels/val",
                "preview"):
        (out / sub).mkdir(parents=True, exist_ok=True)

    paths = sorted(list(raw.glob("*.jpg")) + list(raw.glob("*.jpeg")) +
                   list(raw.glob("*.png")))
    rng = random.Random(seed)
    rng.shuffle(paths)

    n_val = round(len(paths) * val_frac) if len(paths) >= 2 else 0
    if n_val and len(paths) - n_val < 1:
        n_val = 0

    labelled: list[tuple[Path, list, str]] = []
    negatives: list[tuple[Path, str]] = []
    for i, path in enumerate(paths):
        split = "val" if i < n_val else "train"
        lines = label_frame(path, detector, carton_scale, trolley_scale)
        if lines:
            labelled.append((path, lines, split))
        else:
            negatives.append((path, split))

    keep_neg = negatives[: int(len(labelled) * max_negative_frac)]

    summary = {"labelled": len(labelled), "negatives": len(keep_neg),
               "skipped_negatives": len(negatives) - len(keep_neg),
               "boxes": sum(len(l) for _, l, _ in labelled)}
    counts = {CLASS_CARTON: 0, CLASS_TROLLEY: 0}
    previews = 0

    for path, lines, split in labelled:
        shutil.copy(path, out / "images" / split / path.name)
        (out / "labels" / split / (path.stem + ".txt")).write_text(
            "".join(f"{c} {nx:.6f} {ny:.6f} {nw:.6f} {nh:.6f}\n"
                    for c, nx, ny, nw, nh in lines))
        for c, *_ in lines:
            if c in counts:
                counts[c] += 1
        if previews < preview_limit:
            _draw_preview(path, lines, out / "preview" / f"preview_{path.name}",
                          carton_scale, trolley_scale)
            previews += 1

    for path, split in keep_neg:
        shutil.copy(path, out / "images" / split / path.name)
        (out / "labels" / split / (path.stem + ".txt")).write_text("")

    (out / "data.yaml").write_text(
        f"path: {out.resolve()}\n"
        f"train: images/train\n"
        f"val: images/val\n"
        f"names:\n"
        f"  0: carton\n"
        f"  1: trolley\n"
    )

    summary["carton_boxes"] = counts[CLASS_CARTON]
    summary["trolley_boxes"] = counts[CLASS_TROLLEY]
    print(f"dataset: {summary['labelled']} labelled frames "
          f"({summary['carton_boxes']} carton, {summary['trolley_boxes']} trolley boxes), "
          f"{summary['negatives']} negatives kept, "
          f"{summary['skipped_negatives']} skipped -> {out}")
    return summary


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--raw", default="ml/data/raw", help="dir of captured JPEGs")
    ap.add_argument("--out", default="ml/data/yolo", help="YOLO dataset output dir")
    ap.add_argument("--val", type=float, default=0.2, help="validation fraction")
    ap.add_argument("--carton-scale", type=float, default=DEFAULT_CARTON_SCALE,
                    help="object box = marker side * scale (cartons)")
    ap.add_argument("--trolley-scale", type=float, default=DEFAULT_TROLLEY_SCALE,
                    help="object box = marker side * scale (trolleys)")
    ap.add_argument("--max-negative-frac", type=float, default=MAX_NEGATIVE_FRACTION,
                    help="keep unmarked frames as negatives up to this fraction")
    args = ap.parse_args(argv)
    build_dataset(Path(args.raw), Path(args.out), val_frac=args.val,
                  carton_scale=args.carton_scale, trolley_scale=args.trolley_scale,
                  max_negative_frac=args.max_negative_frac)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
