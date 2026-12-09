"""Capture loop: ArUco detection -> board cm -> POST /observations.

Usage (from repo root):
  python -m vision.worker --source <url-or-index> --api http://localhost:8000 [--mode cctv|rack] [--dry-run]

- `--source` is a DroidCam/IP Webcam URL tonight (e.g. http://<phone-ip>:4747/video)
  or a camera index (0, 1, ...) for USB webcams tomorrow.
- `--mode cctv` posts trolley, carton and shelf-marker positions in board cm
  (overhead camera; the shelf markers 20-31 give each rack its live position).
- `--mode rack` posts carton -> (rack, level) from the rack camera.
"""

import argparse
import json
import time

import cv2
import numpy as np

from backend.app import config
from backend.app.models import Observation
from vision import board, rack_view

POST_INTERVAL_S = 0.1  # <= 10 Hz
HOMOGRAPHY_EVERY_N_FRAMES = 30


def make_detector() -> cv2.aruco.ArucoDetector:
    dictionary = cv2.aruco.getPredefinedDictionary(cv2.aruco.DICT_4X4_250)
    params = cv2.aruco.DetectorParameters()
    return cv2.aruco.ArucoDetector(dictionary, params)


def detect(detector: cv2.aruco.ArucoDetector, frame) -> list[tuple[int, float, float]]:
    """All marker detections in one frame as (marker_id, cx, cy) pixels."""
    corners, ids, _rejected = detector.detectMarkers(frame)
    out: list[tuple[int, float, float]] = []
    if ids is None:
        return out
    for marker_corners, mid in zip(corners, ids.flatten()):
        cx = float(marker_corners[0][:, 0].mean())
        cy = float(marker_corners[0][:, 1].mean())
        out.append((int(mid), cx, cy))
    return out


def open_camera(source: str | int):
    cap = cv2.VideoCapture(source)
    # OpenCV defaults to 640x480, which makes 2.5 cm carton markers too small.
    cap.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*"MJPG"))
    cap.set(cv2.CAP_PROP_FRAME_WIDTH, 1920)
    cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 1080)
    return cap


def _cctv_observations(
    detections: list[tuple[int, float, float]], H, ts: float
) -> list[Observation]:
    board_dets = board.dedupe(detections)
    obs: list[Observation] = []
    for mid, px, py in board_dets:
        # corners are used for the homography; shelf markers 20-31 are posted
        # so the store can derive each rack's live position from them
        if mid in config.CORNER_MARKER_IDS:
            continue
        x, y = board.to_board(H, (px, py))
        obs.append(
            Observation(
                ts=ts,
                marker_id=mid,
                x=round(x, 2),
                y=round(y, 2),
                conf=1.0,  # vision has no per-marker score; occlusion logic lowers it later
                source="cctv",
            )
        )
    return obs


def _rack_observations(
    detections: list[tuple[int, float, float]], ts: float
) -> list[Observation]:
    shelf_dets = [d for d in detections if d[0] in config.SHELF_MARKERS]
    lines = rack_view.shelf_lines(shelf_dets)
    obs: list[Observation] = []
    for mid, px, py in board.dedupe(detections):
        if config.CARTON_ID_LO <= mid <= config.CARTON_ID_HI:
            assigned = rack_view.assign((px, py), lines)
            if assigned is None:
                continue
            rack, level = assigned
            obs.append(
                Observation(
                    ts=ts,
                    marker_id=mid,
                    x=0,
                    y=0,
                    conf=1.0,
                    source="rackcam",
                    rack=rack,
                    level=level,
                )
            )
    # trolley and corner markers are ignored in rack mode
    return obs


def run(source: str | int, api: str, mode: str = "cctv", dry_run: bool = False) -> None:
    import httpx

    detector = make_detector()
    cap = open_camera(source)
    H = None
    frame_no = 0
    client = None if dry_run else httpx.Client(timeout=5.0)
    try:
        while True:
            start = time.monotonic()
            ok, frame = cap.read()
            if not ok:
                time.sleep(0.1)
                continue
            frame_no += 1
            detections = detect(detector, frame)
            if mode == "rack":
                obs = _rack_observations(detections, time.time())
            else:
                # recompute H every N frames, reuse the last good H otherwise
                if H is None or frame_no % HOMOGRAPHY_EVERY_N_FRAMES == 1:
                    corners_px = {
                        mid: (px, py)
                        for mid, px, py in detections
                        if mid in config.CORNER_MARKER_IDS
                    }
                    new_H = board.fit_homography(corners_px)
                    if new_H is not None:
                        H = new_H
                if H is None:
                    continue
                obs = _cctv_observations(detections, H, time.time())
            if obs:
                payload = [
                    {
                        "ts": o.ts,
                        "marker_id": o.marker_id,
                        "x": o.x,
                        "y": o.y,
                        "conf": o.conf,
                        "source": o.source,
                        "rack": o.rack,
                        "level": o.level,
                    }
                    for o in obs
                ]
                if dry_run or client is None:
                    print(json.dumps(payload))
                else:
                    client.post(f"{api}/observations", json=payload)
            # <= 10 Hz
            elapsed = time.monotonic() - start
            time.sleep(max(0.0, POST_INTERVAL_S - elapsed))
    finally:
        cap.release()
        if client is not None:
            client.close()


def main() -> None:
    parser = argparse.ArgumentParser(description="TallyChain vision worker")
    parser.add_argument("--source", required=True, help="camera URL or index")
    parser.add_argument("--api", default="http://localhost:8000")
    parser.add_argument("--mode", choices=["cctv", "rack"], default="cctv")
    parser.add_argument("--dry-run", action="store_true", help="print instead of posting")
    args = parser.parse_args()
    source: str | int
    if args.source.isdigit():
        source = int(args.source)
    else:
        source = args.source
    run(source, args.api, mode=args.mode, dry_run=args.dry_run)


if __name__ == "__main__":
    main()
