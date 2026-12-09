"""Run the trained detector on an image or a live stream.

Usage:
  python -m ml.detect --weights ml/models/tally-yolov8n.pt --source img.jpg
  python -m ml.detect --weights ml/models/tally-yolov8n.pt \
      --source http://<esp32-s3-ip>:81/stream
  python -m ml.detect --source 0 --show   # webcam index, show window

Draws boxes, prints per-class counts. Press Ctrl-C (or 'q' with --show) to
stop a stream. Requires ultralytics (pip install -r ml/requirements.txt),
imported lazily.
"""

import argparse
import time
from collections import Counter
from pathlib import Path

import cv2

CLASS_NAMES = {0: "carton", 1: "trolley"}
COLORS = {0: (60, 160, 60), 1: (200, 90, 30)}
IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".bmp", ".webp"}


def parse_source(source: str):
    try:
        return int(source)
    except ValueError:
        return source


def _annotate(frame, boxes) -> Counter:
    counts: Counter = Counter()
    for box in boxes:
        cls = int(box.cls[0])
        conf = float(box.conf[0])
        counts[CLASS_NAMES.get(cls, str(cls))] += 1
        x0, y0, x1, y1 = map(int, box.xyxy[0])
        cv2.rectangle(frame, (x0, y0), (x1, y1), COLORS.get(cls, (255, 255, 255)), 2)
        cv2.putText(frame, f"{CLASS_NAMES.get(cls, cls)} {conf:.2f}",
                    (x0, max(12, y0 - 5)), cv2.FONT_HERSHEY_SIMPLEX, 0.5,
                    COLORS.get(cls, (255, 255, 255)), 1, cv2.LINE_AA)
    return counts


def detect_image(model, source: Path, show: bool) -> None:
    frame = cv2.imread(str(source))
    if frame is None:
        raise SystemExit(f"cannot read image: {source}")
    result = model.predict(frame, verbose=False)[0]
    counts = _annotate(frame, result.boxes)
    cv2.imwrite(str(source.with_stem(source.stem + "_detected")), frame)
    print(f"{source.name}: " + (", ".join(f"{k}: {v}" for k, v in sorted(counts.items()))
                                 or "no detections"))
    if show:
        cv2.imshow("tally detect", frame)
        cv2.waitKey(0)


def detect_stream(model, source, show: bool) -> None:
    cap = cv2.VideoCapture(source)
    if not cap.isOpened():
        raise SystemExit(f"cannot open source: {source!r}")
    try:
        while True:
            ok, frame = cap.read()
            if not ok or frame is None:
                time.sleep(0.5)
                continue
            result = model.predict(frame, verbose=False)[0]
            counts = _annotate(frame, result.boxes)
            print(", ".join(f"{k}: {v}" for k, v in sorted(counts.items()))
                  or "no detections")
            if show:
                cv2.imshow("tally detect", frame)
                if cv2.waitKey(1) & 0xFF == ord("q"):
                    break
    except KeyboardInterrupt:
        pass
    finally:
        cap.release()
        if show:
            cv2.destroyAllWindows()


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--weights", default="ml/models/tally-yolov8n.pt")
    ap.add_argument("--source", required=True,
                    help="image path, stream URL, or webcam index")
    ap.add_argument("--show", action="store_true", help="open a preview window")
    args = ap.parse_args(argv)

    from ultralytics import YOLO  # lazy: heavy and optional

    model = YOLO(args.weights)
    source = parse_source(args.source)
    if isinstance(source, str) and Path(source).suffix.lower() in IMAGE_EXTS \
            and Path(source).exists():
        detect_image(model, Path(source), args.show)
    else:
        detect_stream(model, source, args.show)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
