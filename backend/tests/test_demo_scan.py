"""Demo-mode tests: phone scans move cartons, the camera does not, the floor
plan is regenerated on demand, and /whatif runs the headless simulator."""

import cv2
import numpy as np
from dataclasses import asdict

from fastapi.testclient import TestClient

from backend.app import config, layouts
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
    assert store.cartons[140].sku == "NESCAFE-12"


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


def test_scan_identify_reports_cartons_without_changing_state(tmp_path):
    """A photo with a seeded carton sticker (140) and an unknown one (150):
    /scan/identify reports id, SKU and where each is now, ignores the
    trolley marker, and the state is untouched."""
    client, _store = make_client(tmp_path)
    parts = [marker_png(140), marker_png(150), marker_png(10)]
    images = [
        cv2.imdecode(np.frombuffer(p, dtype=np.uint8), cv2.IMREAD_COLOR) for p in parts
    ]
    canvas = np.full((280, 3 * 280, 3), 255, dtype=np.uint8)
    for i, img in enumerate(images):
        canvas[:, i * 280 : (i + 1) * 280] = img
    ok, buf = cv2.imencode(".png", canvas)
    assert ok
    files = {"image": ("photo.png", buf.tobytes(), "image/png")}
    with client:
        # identify is read-only: the state is byte-for-byte unchanged
        state_before = client.get("/state").json()
        r = client.post("/scan/identify", files=files)
        assert r.status_code == 200
        by_id = {c["marker_id"]: c for c in r.json()["cartons"]}
        assert sorted(by_id) == [140, 150]  # trolley id 10 ignored
        assert client.get("/state").json() == state_before
        # seeded carton: its SKU and where it is now
        assert by_id[140]["sku"] == "NESCAFE-12"
        assert by_id[140]["location"] == "RACK-A"
        assert by_id[140]["level"] == 3
        assert by_id[140]["location_label"] == "Rack A, level 3"
        # unknown carton: SKU from the id ranges, location unknown
        assert by_id[150]["sku"] == "NESCAFE-12"
        assert by_id[150]["location"] is None
        assert by_id[150]["level"] is None
        assert by_id[150]["location_label"] == "New carton"
        # identify again after a scan: the carton reports its new spot.
        # (scanning the unknown sticker onto T1 re-keys one NESCAFE-12 off
        # RACK-A to 150 — the store's re-key rule, not identify's doing)
        client.post("/scan", json={"carton": 150, "to": "T1"})
        r2 = client.post("/scan/identify", files=files)
        c150 = next(c for c in r2.json()["cartons"] if c["marker_id"] == 150)
        assert c150["location"] == "T1"
        assert c150["location_label"] == "On T1"


def test_scan_identify_blank_image_returns_empty_list(tmp_path):
    client, _store = make_client(tmp_path)
    blank = np.full((200, 200, 3), 255, dtype=np.uint8)
    ok, buf = cv2.imencode(".png", blank)
    assert ok
    with client:
        r = client.post(
            "/scan/identify", files={"image": ("blank.png", buf.tobytes(), "image/png")}
        )
    assert r.status_code == 200
    assert r.json() == {"cartons": []}


def test_scan_broadcasts_carton_over_websocket(tmp_path):
    client, _store = make_client(tmp_path)
    with client:
        with client.websocket_connect("/ws") as ws:
            assert ws.receive_json()["type"] == "snapshot"
            client.post("/scan", json={"carton": 104, "to": "RACK-A"})
            msg = ws.receive_json()
            assert msg["type"] == "snapshot"
            got = {c["marker_id"]: c for c in msg["cartons"]}
            assert got[104]["location"] == "RACK-A"


# ---- floor plan layouts, switched on demand ----


def test_floor_regenerate_cycles_layouts_without_a_frame(tmp_path, monkeypatch):
    monkeypatch.setenv("TALLY_CALIBRATION", str(tmp_path / "calibration.json"))
    client, store = make_client(tmp_path)
    with client:
        r0 = client.post("/floor/regenerate")
        assert r0.status_code == 200
        b0 = r0.json()
        assert b0["layout"] == 1
        assert b0["name"] == "aisle"
        assert b0["floor"] == dict(layouts.LAYOUTS[1]["floor"])
        assert [r["id"] for r in b0["racks"]] == ["RACK-A", "RACK-B"]
        assert store.floor == dict(layouts.LAYOUTS[1]["floor"])
        # wraps back to the first layout
        r1 = client.post("/floor/regenerate")
        assert r1.json()["layout"] == 0
        assert r1.json()["name"] == "side"


def test_floor_regenerate_racks_follow_the_layout(tmp_path, monkeypatch):
    monkeypatch.setenv("TALLY_CALIBRATION", str(tmp_path / "calibration.json"))
    client, store = make_client(tmp_path)
    with client:
        client.post("/floor/regenerate")
        expected = {r["id"]: r for r in layouts.LAYOUTS[1]["racks"]}
        for rid, want in expected.items():
            rack = store.racks[rid]
            assert (rack.x, rack.y) == (want["x"], want["y"])
            assert (rack.w, rack.h) == (want["w"], want["h"])


def test_floor_regenerate_reseats_rack_cartons_and_rehomes_trolleys(tmp_path, monkeypatch):
    monkeypatch.setenv("TALLY_CALIBRATION", str(tmp_path / "calibration.json"))
    client, store = make_client(tmp_path)
    with client:
        # T1 exists (marker 10) and carton 104 sits on RACK-A
        client.post("/observations", json=[obs(10, 50.0, 20.0, 0.0)])
        client.post("/scan", json={"carton": 104, "to": "RACK-A"})
        old_rack = store.racks["RACK-A"]
        assert store.cartons[104].x == old_rack.x
        r = client.post("/floor/regenerate")
        assert r.status_code == 200
        # layout 1: the carton follows RACK-A to its new centre...
        new_rack = layouts.LAYOUTS[1]["racks"][0]
        assert (store.cartons[104].x, store.cartons[104].y) == (new_rack["x"], new_rack["y"])
        # ...and T1 parks at the new layout's home position
        home_x, home_y = layouts.LAYOUTS[1]["trolley_home"]["T1"]
        assert (store.trolleys["T1"].x, store.trolleys["T1"].y) == (home_x, home_y)
        assert client.get("/state").json()["layout"] == {"index": 1, "name": "aisle"}


def test_floor_regenerate_broadcasts_floor_racks_and_cartons(tmp_path, monkeypatch):
    monkeypatch.setenv("TALLY_CALIBRATION", str(tmp_path / "calibration.json"))
    client, _store = make_client(tmp_path)
    with client:
        # RACK-B moves between the two layouts, so the carton on it is
        # re-seated and broadcast (RACK-A sits at the same centre in both)
        client.post("/scan", json={"carton": 104, "to": "RACK-B"})
        with client.websocket_connect("/ws") as ws:
            assert ws.receive_json()["type"] == "snapshot"
            client.post("/floor/regenerate")
            # floor, rack x2, trolley (T1 is re-homed from startup), carton
            types = [ws.receive_json()["type"] for _ in range(5)]
        assert types[0] == "floor"
        assert types[1] == "rack"
        assert "carton" in types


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


def test_unknown_sticker_to_trolley_removes_top_shelf_carton_for_everyone():
    """Scanning an unlisted MAGGI sticker onto T1 takes the TOP-shelf MAGGI off
    Rack A, and the broadcast snapshot no longer lists it on the rack."""
    from fastapi.testclient import TestClient
    from backend.app.main import create_app

    app = create_app()
    with TestClient(app) as client:
        with client.websocket_connect("/ws") as ws:
            assert ws.receive_json()["type"] == "snapshot"
            before = [c for c in client.get("/state").json()["cartons"] if c["location"] == "RACK-A"]
            client.post("/scan", json={"carton": 183, "to": "T1"})
            msg = ws.receive_json()
            assert msg["type"] == "snapshot"
            rack_a = [c for c in msg["cartons"] if c["location"] == "RACK-A"]
            assert len(rack_a) == len(before) - 1
            top = max(c["level"] or 0 for c in before if c["sku"] == "MAGGI-30")
            gone = {c["marker_id"] for c in before} - {c["marker_id"] for c in rack_a}
            assert len(gone) == 1
            (gid,) = gone
            assert next(c for c in before if c["marker_id"] == gid)["level"] == top
            assert any(c["marker_id"] == 183 and c["location"] == "T1" for c in msg["cartons"])
            assert len(msg["cartons"]) == len(client.get("/state").json()["cartons"])
