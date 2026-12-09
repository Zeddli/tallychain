"""Demo-mode tests: phone scans move cartons, the camera does not, the floor
plan is regenerated on demand, and /whatif runs the headless simulator."""

import cv2
import numpy as np
from dataclasses import asdict

from fastapi.testclient import TestClient

from backend.app import calibration, config
from backend.app.main import create_app, tick
from backend.app.models import Observation
from backend.app.store import Store
from sim.simulator import WhatIfParams, simulate


def make_client(tmp_path):
    store = Store(str(tmp_path / "demo-test.db"))
    app = create_app(store=store, run_tick_loop=False)
    return TestClient(app), store


def obs(marker_id, x, y, ts, source="cctv", **kw):
    return asdict(Observation(ts=ts, marker_id=marker_id, x=x, y=y, conf=1.0, source=source, **kw))


def marker_png(marker_id: int, quiet: int = 40, side: int = 200) -> bytes:
    dictionary = cv2.aruco.getPredefinedDictionary(cv2.aruco.DICT_4X4_250)
    image = cv2.aruco.generateImageMarker(dictionary, marker_id, side)
    image = cv2.copyMakeBorder(image, quiet, quiet, quiet, quiet, cv2.BORDER_CONSTANT, value=255)
    ok, buf = cv2.imencode(".png", image)
    assert ok
    return buf.tobytes()


# ---- scan mode: cameras never move cartons ----


def test_camera_observations_do_not_create_or_move_cartons(tmp_path):
    client, store = make_client(tmp_path)
    with client:
        # a carton the camera has never seen does not appear
        client.post("/observations", json=[obs(105, 44.0, 12.0, 0.0)])
        assert 105 not in store.cartons
        # scan carton 105 onto T1, park T1, then let the camera see 105 on
        # the rack: its location must not change
        r = client.post("/scan", json={"carton": 105, "to": "T1"})
        assert r.status_code == 200
        client.post("/observations", json=[obs(10, 60.0, 40.0, 1.0)])
        for t in range(2, 6):
            client.post("/observations", json=[obs(10, 60.0, 40.0, float(t)), obs(105, 44.0, 12.0, float(t))])
        assert store.cartons[105].location == "T1"
        assert store.cartons[105].last_seen_ts == 5.0  # last_seen still refreshes
        # no missing alerts from camera-driven detection
        tick(store, 30.0)
    assert not any(a.kind == "missing" for a in store.alerts)


def test_scan_sets_location_and_logs_event(tmp_path):
    client, store = make_client(tmp_path)
    with client:
        client.post("/observations", json=[obs(10, 60.0, 40.0, 0.0)])
        r = client.post("/scan", json={"carton": 104, "to": "T1"})
        assert r.status_code == 200
        body = r.json()
        assert body["marker_id"] == 104
        assert body["sku"] == "MILO-24"  # ids 100-129 are MILO-24
        assert body["location"] == "T1"
    assert store.cartons[104].location == "T1"
    assert store.trolleys["T1"].contents == {"MILO-24": 1}
    scans = [e for e in store.events if e.get("type") == "scan"]
    assert len(scans) == 1 and scans[0]["dst"] == "T1"


def test_scan_accepts_string_id_and_floor_destination(tmp_path):
    client, store = make_client(tmp_path)
    with client:
        r = client.post("/scan", json={"carton": "104", "to": "FLOOR"})
        assert r.status_code == 200
        assert r.json()["location"] == "FLOOR"
    assert store.cartons[104].location == "FLOOR"


def test_scan_unknown_carton_gets_default_sku(tmp_path):
    client, store = make_client(tmp_path)
    with client:
        r = client.post("/scan", json={"carton": 230, "to": "RACK-B"})
        assert r.status_code == 200
        assert r.json()["sku"] == "PAMPERS-4"  # same rule as a first sighting
    assert store.cartons[230].sku == "PAMPERS-4"
    assert store.cartons[230].location == "RACK-B"


def test_scan_bad_destination_is_422(tmp_path):
    client, _store = make_client(tmp_path)
    with client:
        assert client.post("/scan", json={"carton": 104, "to": "MOON"}).status_code == 422
        assert client.post("/scan", json={"carton": 104, "to": 7}).status_code == 422
        assert client.post("/scan", json={"to": "T1"}).status_code == 422
        assert client.post("/scan", json={"carton": 99, "to": "T1"}).status_code == 422


def test_scan_photo_applies_each_carton_and_ignores_trolley_ids(tmp_path):
    """A photo with carton stickers 104 and 140 plus the trolley marker 10:
    only the cartons are scanned onto the destination."""
    client, store = make_client(tmp_path)
    # compose one image with all three markers, well separated
    parts = [marker_png(104), marker_png(140), marker_png(10)]
    images = [
        cv2.imdecode(np.frombuffer(p, dtype=np.uint8), cv2.IMREAD_COLOR) for p in parts
    ]
    canvas = np.full((280, 3 * 280, 3), 255, dtype=np.uint8)
    for i, img in enumerate(images):
        canvas[:, i * 280 : (i + 1) * 280] = img
    ok, buf = cv2.imencode(".png", canvas)
    assert ok
    with client:
        r = client.post(
            "/scan/photo",
            data={"to": "T1"},
            files={"image": ("photo.png", buf.tobytes(), "image/png")},
        )
    assert r.status_code == 200
    body = r.json()
    assert body["marker_ids"] == [104, 140]  # trolley id 10 ignored
    assert [a["carton"] for a in body["applied"]] == [104, 140]
    assert store.cartons[104].location == "T1"
    assert store.cartons[140].location == "T1"
    assert store.cartons[104].sku == "MILO-24"
    assert store.cartons[140].sku == "DETTOL-12"


def test_scan_photo_bad_destination_is_422(tmp_path):
    client, _store = make_client(tmp_path)
    png = marker_png(104)
    with client:
        r = client.post(
            "/scan/photo",
            data={"to": "MOON"},
            files={"image": ("photo.png", png, "image/png")},
        )
    assert r.status_code == 422


def test_scan_broadcasts_carton_over_websocket(tmp_path):
    client, _store = make_client(tmp_path)
    with client:
        with client.websocket_connect("/ws") as ws:
            assert ws.receive_json()["type"] == "snapshot"
            client.post("/scan", json={"carton": 104, "to": "RACK-A"})
            msg = ws.receive_json()
            assert msg["type"] == "carton"
            assert msg["data"]["marker_id"] == 104
            assert msg["data"]["location"] == "RACK-A"


# ---- floor plan regenerated on demand ----


def test_floor_regenerate_409_without_frame(tmp_path, monkeypatch):
    monkeypatch.setenv("TALLY_CALIBRATION", str(tmp_path / "calibration.json"))
    client, _store = make_client(tmp_path)
    with client:
        r = client.post("/floor/regenerate")
        assert r.status_code == 409
        assert "frame" in r.json()["detail"].lower()


def test_floor_regenerate_rebuilds_floor_and_racks(tmp_path, monkeypatch):
    monkeypatch.setenv("TALLY_CALIBRATION", str(tmp_path / "calibration.json"))
    client, store = make_client(tmp_path)
    calibration.save_vision({"px_per_cm": 16.0})
    calibration.save_racks(
        [{"id": "RACK-A", "x": 40.0, "y": 12.0, "w": 30.0, "h": 14.0}]
    )
    # a 640x480 overhead frame: floor = 640/16 x 480/16 = 40 x 30 cm
    frame = np.full((480, 640, 3), 200, dtype=np.uint8)
    ok, jpg = cv2.imencode(".jpg", frame)
    assert ok
    with client:
        client.post(
            "/calibration/frame", params={"cam": "overhead"}, content=jpg.tobytes()
        )
        r = client.post("/floor/regenerate")
        assert r.status_code == 200
        body = r.json()
        assert body["floor"] == {"w": 40.0, "h": 30.0}
        assert body["racks"][0]["id"] == "RACK-A"
        assert (body["racks"][0]["x"], body["racks"][0]["y"]) == (40.0, 12.0)
        assert client.get("/state").json()["floor"] == {"w": 40.0, "h": 30.0}
    assert store.floor == {"w": 40.0, "h": 30.0}


def test_floor_regenerate_without_scale_is_409(tmp_path, monkeypatch):
    monkeypatch.setenv("TALLY_CALIBRATION", str(tmp_path / "calibration.json"))
    client, _store = make_client(tmp_path)
    frame = np.full((480, 640, 3), 200, dtype=np.uint8)  # no markers visible
    ok, jpg = cv2.imencode(".jpg", frame)
    assert ok
    with client:
        client.post(
            "/calibration/frame", params={"cam": "overhead"}, content=jpg.tobytes()
        )
        r = client.post("/floor/regenerate")
        assert r.status_code == 409
        assert "scale" in r.json()["detail"].lower()


def test_floor_regenerate_uses_markers_when_scale_missing(tmp_path, monkeypatch):
    monkeypatch.setenv("TALLY_CALIBRATION", str(tmp_path / "calibration.json"))
    client, _store = make_client(tmp_path)
    # a trolley marker printed at exactly 1.8 cm per side at 72 px/cm scale:
    # draw the marker at 144 px side -> px_per_cm = 144 / 1.8 = 80
    dictionary = cv2.aruco.getPredefinedDictionary(cv2.aruco.DICT_4X4_250)
    image = cv2.aruco.generateImageMarker(dictionary, 10, 144)
    frame = np.full((800, 1200, 3), 255, dtype=np.uint8)
    frame[100:244, 100:244] = cv2.cvtColor(image, cv2.COLOR_GRAY2BGR)
    ok, jpg = cv2.imencode(".jpg", frame)
    assert ok
    with client:
        client.post(
            "/calibration/frame", params={"cam": "overhead"}, content=jpg.tobytes()
        )
        r = client.post("/floor/regenerate")
        assert r.status_code == 200
        body = r.json()
        # JPEG + corner refinement make the measured scale a little noisy
        assert abs(body["floor"]["w"] - 15.0) < 0.5
        assert abs(body["floor"]["h"] - 10.0) < 0.5


# ---- what-if simulator ----


def test_simulate_is_deterministic_and_sane():
    p = WhatIfParams(trolleys=2, racks=2, cameras=1, demand_per_hour=30, reserve_floor=2, shift_minutes=60)
    a = simulate(p)
    b = simulate(p)
    assert a == b
    assert a["stockouts"] >= 0
    assert a["avg_wait_s"] >= 0.0
    assert 0.0 <= a["trolley_utilisation_pct"] <= 100.0
    assert a["detection_coverage"] == 0.5
    # more cameras -> fewer missed detections
    more = simulate(WhatIfParams(cameras=4, shift_minutes=60))
    assert more["detection_coverage"] == 1.0
    assert more["missed_detections"] == 0
