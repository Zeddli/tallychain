# ml/ — self-labelling YOLO pipeline (SYNTHETIC SAMPLE included)

Standalone, separate from the live demo: nothing in `backend/`, `vision/` or
`web/` imports or depends on this folder. The only shared code is a **read-only
import** of the ArUco detector setup (`make_detector` / `detect`) from
`vision/worker.py`, so auto-labelling uses exactly the same marker parameters
as the running system.

## The self-labelling idea

The demo already covers the scene with ArUco markers (DICT_4X4_250):
cartons carry ids 100-249, trolleys T1-T3 carry ids 10-12. Those markers give
us *free ground truth* in every camera frame:

1. **capture** — sample frames from the ESP32-S3 camera stream.
2. **autolabel** — detect the markers with the demo's detector. A marker id
   becomes a class (cartons -> 0, trolleys -> 1). Because the marker is only a
   *sticker* on the object, the object box is derived from the marker: a
   square centred on the marker with side = marker side × scale (cartons ×3,
   trolleys ×4, both configurable), clipped to the image. Output is the
   standard Ultralytics layout with normalised xywh labels. Frames with no
   markers are kept as negatives (empty label files) up to 20%.
3. **train** — fit a lightweight YOLOv8n on those labels (CPU is fine).
4. **detect** — the trained model then *finds cartons and trolleys without
   any marker*, i.e. it learns "what a carton looks like" from the
   marker-labelled frames.

## Try it end-to-end right now (no camera needed)

Generate a small synthetic sample (`ml/sample/synthetic_*.jpg`, 40 images,
clearly named **synthetic**, not committed) to run the whole pipeline:

```bash
# 0. make the synthetic sample frames
python -m ml.make_sample
# 1. auto-label the synthetic frames (needs opencv-contrib, already installed)
python -m ml.autolabel --raw ml/sample --out ml/data/yolo --val 0.2
#    -> check ml/data/yolo/preview/ for drawn boxes

# 2. train (needs ultralytics: pip install -r ml/requirements.txt; CPU by default)
python -m ml.train --data ml/data/yolo/data.yaml --epochs 40 --imgsz 640
#    -> prints mAP50 / mAP50-95, saves ml/models/tally-yolov8n.pt

# 3. detect
python -m ml.detect --weights ml/models/tally-yolov8n.pt --source ml/sample/synthetic_000.jpg
```

## Real data (ESP32-S3 camera)

```bash
# 1. capture frames every 0.5s for 5 minutes (near-duplicates are skipped)
python -m ml.capture --source http://<esp32-s3-ip>:81/stream \
    --out ml/data/raw --every 0.5 --minutes 5
#    (a webcam index also works: --source 0)

# 2. auto-label (tune the sticker->object scales if boxes are too tight/loose)
python -m ml.autolabel --raw ml/data/raw --out ml/data/yolo --val 0.2

# 3. train, 4. detect on a live stream
python -m ml.train --data ml/data/yolo/data.yaml --epochs 40 --imgsz 640
python -m ml.detect --weights ml/models/tally-yolov8n.pt \
    --source http://<esp32-s3-ip>:81/stream
```

`ml/sample/`, `ml/data/` and `ml/models/` are gitignored (generated
locally).

## Honest limits

- **Small dataset.** A 5-minute capture yields maybe a few hundred
  near-unique frames; YOLOv8n will fit this domain but will not generalise
  far beyond it.
- **Domain = this mini warehouse.** The detector learns this camera angle,
  this lighting, this floor, these object sizes. Expect degraded accuracy on
  new cameras or scenes; retrain per setup.
- **Boxes are approximations.** They are derived from sticker position and a
  scale factor, not hand-annotated. If markers sit near object edges, boxes
  will be offset accordingly — tune `--carton-scale` / `--trolley-scale` by
  eye using `ml/data/yolo/preview/`.
- **Sticker leakage.** Nearly every positive frame contains an ArUco sticker,
  so the model may partly key on the sticker pattern. Keep negative frames
  (marker-free cartons/trolleys if you can) and evaluate on frames without
  stickers to know the honest accuracy.
- **Synthetic sample ≠ real data.** `ml/sample/` exists only so the pipeline
  runs end-to-end without hardware; training only on it proves plumbing, not
  detection quality.
