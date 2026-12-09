"""Capture loop: ArUco detection -> floor cm -> POST /observations.

Usage (from repo root):
  python -m vision.worker --source <url-or-index> --api http://localhost:8000 [--mode cctv|rack] [--dry-run]

- `--source` is an IP Webcam/DroidCam URL (e.g. http://<phone-ip>:8080/video)
  or a camera index (0, 1, ...) for USB webcams.
- `--mode cctv` posts trolley, carton and (fallback) shelf-marker positions
  in floor cm. Table setup: the floor plan is the camera frame; scale comes
  from marker sizes (vision/scale.py). If all four corner markers (0-3) are
  seen, the board homography is used instead (optional legacy mode).
- `--mode rack` posts carton -> (rack, level) from the rack camera, using
  the shelf lines calibrated in /setup ("Rack camera" tab); shelf markers
  20-31 remain a fallback when they are seen.
"""

import argparse
import json
import os
import time

import cv2
import numpy as np

from backend.app import calibration, config, layouts
from backend.app.models import Observation
from vision import board, rack_view, scale

POST_INTERVAL_S = 0.1  # <= 10 Hz
HOMOGRAPHY_EVERY_N_FRAMES = 30
SCALE_PERSIST_MIN_CHANGE = 0.02  # persist px_per_cm after >2% change
FRAME_POST_INTERVAL_S = 0.1  # ~10 fps: latest JPEG -> backend relay (/camera/stream)
FRAME_MAX_WIDTH = 960  # downscale before posting (the relay serves browsers)
FLOOR_FETCH_INTERVAL_S = 5.0  # re-read the active floor size from the backend


def _fetch_floor(client, api: str, previous: dict) -> dict:
    """The active floor size in cm from GET /state (layouts.py, switched by
    POST /floor/regenerate). Trolley observations are normalised to it."""
    if client is None:
        return previous
    try:
        r = client.get(f"{api}/state")
        floor = r.json().get("floor")
        if isinstance(floor, dict) and floor.get("w") and floor.get("h"):
            return {"w": float(floor["w"]), "h": float(floor["h"])}
    except Exception:
        pass
    return previous


def tuned_params() -> cv2.aruco.DetectorParameters:
    """Detector parameters tuned for the small table markers (~15-25 px at 1080p)."""
    params = cv2.aruco.DetectorParameters()
    params.cornerRefinementMethod = cv2.aruco.CORNER_REFINE_SUBPIX
    params.minMarkerPerimeterRate = 0.01  # default 0.03 misses small markers
    params.adaptiveThreshWinSizeMin = 3
    return params


def make_detector() -> cv2.aruco.ArucoDetector:
    dictionary = cv2.aruco.getPredefinedDictionary(cv2.aruco.DICT_4X4_250)
    return cv2.aruco.ArucoDetector(dictionary, tuned_params())


def detect(
    detector: cv2.aruco.ArucoDetector, frame
) -> list[tuple[int, float, float, float]]:
    """All marker detections in one frame as (marker_id, cx, cy, side_px)."""
    corners, ids, _rejected = detector.detectMarkers(frame)
    out: list[tuple[int, float, float, float]] = []
    if ids is None:
        return out
    for marker_corners, mid in zip(corners, ids.flatten()):
        cx = float(marker_corners[0][:, 0].mean())
        cy = float(marker_corners[0][:, 1].mean())
        side = float(np.linalg.norm(marker_corners[0][0] - marker_corners[0][1]))
        out.append((int(mid), cx, cy, side))
    return out


def open_camera(source: str | int):
    cap = cv2.VideoCapture(source)
    # OpenCV defaults to 640x480, which makes 1 cm carton markers invisible.
    cap.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*"MJPG"))
    cap.set(cv2.CAP_PROP_FRAME_WIDTH, 1920)
    cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 1080)
    if isinstance(source, str) and source.startswith("http"):
        return _LatestFrame(cap)
    return cap


class _LatestFrame:
    """Drain a network stream in a thread and keep only the newest frame,
    so slow detection never lags behind the live camera."""

    def __init__(self, cap):
        import threading
        self._cap = cap
        self._frame = None
        self._lock = threading.Lock()
        self._fresh = threading.Event()
        threading.Thread(target=self._run, daemon=True).start()

    def _run(self):
        while True:
            ok, frame = self._cap.read()
            if not ok:
                time.sleep(0.1)
                continue
            with self._lock:
                self._frame = frame
            self._fresh.set()

    def read(self):
        if not self._fresh.wait(timeout=5):
            return False, None
        self._fresh.clear()
        with self._lock:
            return True, self._frame

    def release(self):
        self._cap.release()

    def __getattr__(self, name):
        return getattr(self._cap, name)


def _floor_detections(
    detections: list[tuple[int, float, float, float]],
    px_scale: scale.PixelScale,
    H,
    ts: float,
) -> list[Observation]:
    points = board.dedupe(
        [(mid, x, y) for mid, x, y, _side in detections if mid not in config.TROLLEY_MARKERS]
    )
    obs: list[Observation] = []
    for mid, px, py in points:
        if H is not None:
            x, y = board.to_board(H, (px, py))
        else:
            if px_scale.px_per_cm is None:
                continue  # no scale yet; nothing sane to report
            x, y = px_scale.to_cm((px, py))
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


def _trolley_observations(
    detections: list[tuple[int, float, float, float]],
    frame_w: float,
    frame_h: float,
    floor: dict,
    ts: float,
) -> list[Observation]:
    """Trolley markers ride the floor plan itself: their pixel position is
    normalised to the frame size (x/w * floor_w, y/h * floor_h), so they
    follow the camera even without a px_per_cm scale."""
    obs: list[Observation] = []
    for mid, px, py, _side in detections:
        if mid not in config.TROLLEY_MARKERS:
            continue
        x = px / frame_w * floor["w"]
        y = py / frame_h * floor["h"]
        obs.append(
            Observation(ts=ts, marker_id=mid, x=round(x, 2), y=round(y, 2), conf=1.0, source="cctv")
        )
    return obs


def _calibrated_lines(max_levels: int = 4) -> list[tuple[str, int, float, float, float]]:
    """(rack, level, x0, x1, y) tuples from calibration.json rackcam lines.

    Lines are stored bottom-first (level 1 = floor shelf). The file is
    re-read only when its mtime changes (checked every frame, cheap).
    """
    global _LINE_CACHE  # noqa: F824
    try:
        mtime = os.path.getmtime(calibration.path())
    except OSError:
        return []
    if _LINE_CACHE[0] != mtime:
        lines: list[tuple[str, int, float, float, float]] = []
        for rack, view in calibration.load_rackcam().items():
            for i, line in enumerate(view.get("lines", [])):
                lines.append((rack, i + 1, line["x0"], line["x1"], line["y"]))
        _LINE_CACHE = (mtime, lines)
    return _LINE_CACHE[1]


_LINE_CACHE: tuple[float, list[tuple[str, int, float, float, float]]] = (0.0, [])


def _rack_observations(
    detections: list[tuple[int, float, float, float]], ts: float, lines
) -> list[Observation]:
    if not lines:
        # fallback: shelf markers on the rack fronts (legacy sticker setup)
        shelf_dets = [
            (mid, x, y) for mid, x, y, _side in detections if mid in config.SHELF_MARKERS
        ]
        lines = rack_view.shelf_lines(shelf_dets)
    obs: list[Observation] = []
    for mid, px, py in board.dedupe([(mid, x, y) for mid, x, y, _side in detections]):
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
    # table mode: start from the persisted scale so the first frames already
    # have cm coordinates even before a sized marker is re-detected
    initial = calibration.load_vision().get("px_per_cm")
    px_scale = scale.PixelScale(initial=float(initial) if initial else None)
    last_scale_posted: float | None = None
    # active floor size (layout) from the backend; refreshed every 5 s and
    # used to normalise trolley marker positions
    floor = layouts.get(0)["floor"]
    last_floor_fetch = 0.0
    try:
        while True:
            start = time.monotonic()
            ok, frame = cap.read()
            if not ok:
                time.sleep(0.1)
                continue
            frame_no += 1
            _post_frame(client, api, frame, "rack" if mode == "rack" else "overhead", dry_run)
            detections = detect(detector, frame)
            if mode == "rack":
                obs = _rack_observations(
                    detections, time.time(), _calibrated_lines()
                )
            else:
                if time.monotonic() - last_floor_fetch >= FLOOR_FETCH_INTERVAL_S:
                    last_floor_fetch = time.monotonic()
                    floor = _fetch_floor(client, api, floor)
                # optional legacy mode: homography when all 4 corners are seen
                if H is None or frame_no % HOMOGRAPHY_EVERY_N_FRAMES == 1:
                    corners_px = {
                        mid: (px, py)
                        for mid, px, py, _side in detections
                        if mid in config.CORNER_MARKER_IDS
                    }
                    new_H = board.fit_homography(corners_px)
                    H = new_H  # None = table mode (no corner requirement)
                if H is None:
                    px_scale.update(scale.estimate_px_per_cm(detections))
                    last_scale_posted = _persist_scale(
                        client, api, px_scale, last_scale_posted, dry_run
                    )
                    # The floor plan is NOT rebuilt from every frame: the
                    # dashboard's "Regenerate floor plan" button calls
                    # POST /floor/regenerate, which reuses the latest frame
                    # plus the px_per_cm persisted here.
                obs = _floor_detections(detections, px_scale, H, time.time())
                # trolleys are normalised to the frame, not to px_per_cm
                h_px, w_px = frame.shape[:2]
                obs = _trolley_observations(detections, w_px, h_px, floor, time.time()) + obs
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


def _persist_scale(
    client, api: str, px_scale: scale.PixelScale, last_posted: float | None, dry_run: bool
) -> float | None:
    """Keep the last good px_per_cm in calibration.json (worker-local).

    Returns the updated last-posted value."""
    v = px_scale.px_per_cm
    if v is None or client is None or dry_run:
        return last_posted
    if last_posted is None or abs(v - last_posted) / last_posted > SCALE_PERSIST_MIN_CHANGE:
        calibration.save_vision({"px_per_cm": round(v, 3)})
        return v
    return last_posted


def _post_frame(client, api: str, frame, cam: str, dry_run: bool) -> None:
    """Send the latest JPEG to the backend (~10 fps, q70, width <= 960).

    The backend relays it to any number of browsers via /camera/stream and
    keeps it in memory for /setup."""
    if client is None or dry_run:
        return
    now = time.monotonic()
    if now - _post_frame.last < FRAME_POST_INTERVAL_S:
        return
    _post_frame.last = now
    if frame.shape[1] > FRAME_MAX_WIDTH:
        k = FRAME_MAX_WIDTH / frame.shape[1]
        frame = cv2.resize(frame, (FRAME_MAX_WIDTH, int(frame.shape[0] * k)))
    ok, buf = cv2.imencode(".jpg", frame, [int(cv2.IMWRITE_JPEG_QUALITY), 70])
    if not ok:
        return
    try:
        client.post(
            f"{api}/calibration/frame",
            params={"cam": cam, "src": _post_frame.src},
            content=buf.tobytes(),
            headers={"Content-Type": "image/jpeg"},
        )
    except Exception:
        pass  # the /setup snapshot is a nicety; observations still flow


_post_frame.last = 0.0
_post_frame.src = None  # set in main() when the source is an http stream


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
        if source.startswith("http"):
            _post_frame.src = source
    run(source, args.api, mode=args.mode, dry_run=args.dry_run)


if __name__ == "__main__":
    main()
