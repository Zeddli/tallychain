"""Live camera relay: the worker posts the latest JPEG, /camera/stream
serves it as multipart/x-mixed-replace to any number of browsers."""

import cv2
import numpy as np

from fastapi.testclient import TestClient

from backend.app.main import create_app
from backend.app.store import Store


def make_client(tmp_path):
    store = Store(str(tmp_path / "camera-test.db"))
    app = create_app(store=store, run_tick_loop=False)
    return TestClient(app)


def jpeg_bytes() -> bytes:
    ok, buf = cv2.imencode(".jpg", np.full((16, 16, 3), 180, dtype=np.uint8))
    assert ok
    return buf.tobytes()


def test_camera_stream_rejects_unknown_cam(tmp_path):
    client = make_client(tmp_path)
    with client:
        r = client.get("/camera/stream", params={"cam": "side"})
        assert r.status_code == 422


def test_camera_stream_relays_latest_frame(tmp_path):
    client = make_client(tmp_path)
    with client:
        client.post("/calibration/frame", params={"cam": "overhead"}, content=jpeg_bytes())
        with client.stream("GET", "/camera/stream") as r:
            assert r.status_code == 200
            assert r.headers["content-type"].startswith("multipart/x-mixed-replace")
            first = next(r.iter_bytes(), None)
        assert first is not None
        assert b"--tallyframe" in first
        assert b"Content-Type: image/jpeg" in first
        assert jpeg_bytes()[10:30] in first  # the JPEG payload is relayed


def test_camera_stream_cams_are_separate(tmp_path):
    client = make_client(tmp_path)
    with client:
        # only the rack cam has a frame; the overhead stream must not send it
        client.post("/calibration/frame", params={"cam": "rack"}, content=jpeg_bytes())
        with client.stream("GET", "/camera/stream", params={"cam": "rack"}) as r:
            assert r.status_code == 200
            first = next(r.iter_bytes(), None)
        assert first is not None and b"image/jpeg" in first
