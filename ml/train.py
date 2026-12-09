"""Train a YOLOv8n detector on the auto-labelled dataset.

Usage:
  python -m ml.train --data ml/data/yolo/data.yaml --epochs 40 --imgsz 640

Requires ultralytics (pip install -r ml/requirements.txt); imported lazily so
the rest of the repo works without it. Runs on CPU by default. Best weights
are copied to ml/models/tally-yolov8n.pt and mAP50 / mAP50-95 are printed.
"""

import argparse
import shutil
from pathlib import Path

DEFAULT_WEIGHTS_OUT = "ml/models/tally-yolov8n.pt"


def train(data: str, epochs: int = 40, imgsz: int = 640,
          model: str = "yolov8n.pt", device: str = "cpu",
          weights_out: str = DEFAULT_WEIGHTS_OUT) -> Path:
    """Run ultralytics training; return the path of the saved best weights."""
    from ultralytics import YOLO  # lazy: heavy and optional

    yolo = YOLO(model)
    yolo.train(data=data, epochs=epochs, imgsz=imgsz, device=device,
               project="ml/runs", name="tally", exist_ok=True)
    metrics = yolo.val()
    print(f"mAP50:    {metrics.box.map50:.4f}")
    print(f"mAP50-95: {metrics.box.map:.4f}")

    best = Path(yolo.trainer.save_dir or "ml/runs/tally") / "weights" / "best.pt"
    if not best.exists():
        raise SystemExit(f"training finished but {best} is missing")
    out = Path(weights_out)
    out.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy(best, out)
    print(f"best weights -> {out}")
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--data", default="ml/data/yolo/data.yaml",
                    help="path to data.yaml from ml.autolabel")
    ap.add_argument("--epochs", type=int, default=40)
    ap.add_argument("--imgsz", type=int, default=640)
    ap.add_argument("--model", default="yolov8n.pt",
                    help="starting checkpoint (auto-downloaded by ultralytics)")
    ap.add_argument("--device", default="cpu", help="'cpu' or e.g. '0' for GPU")
    ap.add_argument("--weights-out", default=DEFAULT_WEIGHTS_OUT)
    args = ap.parse_args(argv)
    train(args.data, epochs=args.epochs, imgsz=args.imgsz, model=args.model,
          device=args.device, weights_out=args.weights_out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
