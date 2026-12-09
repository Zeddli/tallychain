"""Table setup: rack calibration without stickers.

POST /calibration/frame keeps the latest camera JPEG in memory (GET
/calibration/snapshot serves it to the /setup page); POST /calibration/racks
persists the drawn racks to calibration.json and installs them in the store.
"""

import pytest
from fastapi.testclient import TestClient

from backend.app import calibration, config, layouts
from backend.app.main import create_app
from backend.app.models import RackState
from backend.app.store import Store


def make_client(tmp_path):
    store = Store(str(tmp_path / "cal-test.db"))
    app = create_app(store=store, run_tick_loop=False)
    client = TestClient(app)
    return client, store


RACKS = [
    {"id": "RACK-A", "x": 44.0, "y": 12.0, "w": 16.0, "h": 8.0},
    {"id": "RACK-B", "x": 12.0, "y": 12.0, "w": 16.0, "h": 8.0},
]


@pytest.fixture(autouse=True)
def _hermetic_calibration_file(tmp_path, monkeypatch):
    """Every test in this module reads/writes its own calibration.json."""
    monkeypatch.setenv("TALLY_CALIBRATION", str(tmp_path / "calibration.json"))


# ---- snapshots (frames stay on the laptop) ----

def test_snapshot_without_frame_is_404(tmp_path):
    client, _store = make_client(tmp_path)
    with client:
        r = client.get("/calibration/snapshot", params={"cam": "overhead"})
        assert r.status_code == 404


def test_frame_roundtrip_keeps_latest_jpeg_in_memory(tmp_path):
    client, _store = make_client(tmp_path)
    with client:
        r = client.post(
            "/calibration/frame",
            params={"cam": "overhead"},
            content=b"jpeg-bytes-1",
            headers={"Content-Type": "image/jpeg"},
        )
        assert r.status_code == 200
        r = client.post(
            "/calibration/frame",
            params={"cam": "overhead"},
            content=b"jpeg-bytes-2",
            headers={"Content-Type": "image/jpeg"},
        )
        assert r.status_code == 200
        snap = client.get("/calibration/snapshot", params={"cam": "overhead"})
        assert snap.status_code == 200
        assert snap.content == b"jpeg-bytes-2"
        assert snap.headers["content-type"].startswith("image/jpeg")
        # rack camera frames live under their own cam key
        assert client.get("/calibration/snapshot", params={"cam": "rack"}).status_code == 404


def test_frame_rejects_bad_cam_and_empty_body(tmp_path):
    client, _store = make_client(tmp_path)
    with client:
        assert client.post("/calibration/frame", params={"cam": "side"}, content=b"x").status_code == 422
        assert (
            client.post("/calibration/frame", params={"cam": "overhead"}, content=b"").status_code
            == 422
        )


# ---- racks ----

def test_post_racks_assigns_ids_and_updates_state(tmp_path, monkeypatch):
    monkeypatch.setenv("TALLY_CALIBRATION", str(tmp_path / "calibration.json"))
    client, store = make_client(tmp_path)
    with client:
        r = client.post("/calibration/racks", json=[{"x": 44, "y": 12, "w": 16, "h": 8}])
        assert r.status_code == 200
        state = client.get("/state").json()
    # first rack = pick face RACK-A, whatever the payload said
    racks = {r["id"]: r for r in state["racks"]}
    assert set(racks) == {"RACK-A"}
    rack = racks["RACK-A"]
    assert (rack["x"], rack["y"]) == (44.0, 12.0)
    assert (rack["w"], rack["h"]) == (16.0, 8.0)
    assert rack["levels"] == config.RACK_LEVELS == 4
    # persisted
    assert [r["id"] for r in calibration.load_racks()] == ["RACK-A"]


def test_post_racks_one_to_four_and_errors(tmp_path, monkeypatch):
    monkeypatch.setenv("TALLY_CALIBRATION", str(tmp_path / "calibration.json"))
    client, store = make_client(tmp_path)
    with client:
        four = [{"x": 10 * (i + 1), "y": 10, "w": 16, "h": 8} for i in range(4)]
        r = client.post("/calibration/racks", json=four)
        assert r.status_code == 200
        assert [r["id"] for r in r.json()["racks"]] == ["RACK-A", "RACK-B", "RACK-C", "RACK-D"]
        assert client.post("/calibration/racks", json=four + [{"x": 1, "y": 1, "w": 2, "h": 2}]).status_code == 422
        assert client.post("/calibration/racks", json=[]).status_code == 422
        assert client.post("/calibration/racks", json=[{"x": 1, "y": 1}]).status_code == 422
        assert client.post("/calibration/racks", json=[{"x": 1, "y": 1, "w": -2, "h": 2}]).status_code == 422


def test_get_calibration_racks_empty_before_setup(tmp_path):
    client, _store = make_client(tmp_path)
    with client:
        assert client.get("/calibration/racks").json() == {"racks": []}


def test_startup_applies_the_active_layout(tmp_path, monkeypatch):
    """Startup puts the store on layout 0 (side): the internal layout, not
    the persisted /setup racks, defines the floor plan."""
    monkeypatch.setenv("TALLY_CALIBRATION", str(tmp_path / "calibration.json"))
    calibration.save_racks(RACKS)
    store = Store(str(tmp_path / "s.db"))
    app = create_app(store=store, run_tick_loop=False)
    client = TestClient(app)
    with client:
        state = client.get("/state").json()
    lay = layouts.LAYOUTS[0]
    want_a = next(r for r in lay["racks"] if r["id"] == "RACK-A")
    assert state["layout"] == {"index": 0, "name": "side"}
    assert state["floor"] == dict(lay["floor"])
    racks = {r["id"]: r for r in state["racks"]}
    assert (racks["RACK-A"]["x"], racks["RACK-A"]["y"]) == (want_a["x"], want_a["y"])
    assert racks["RACK-A"]["w"] == want_a["w"]
    assert racks["RACK-B"]["levels"] == 4


def test_store_apply_calibration_racks(tmp_path):
    store = Store(str(tmp_path / "s.db"))
    store.apply_calibration_racks(RACKS)
    assert set(store.racks) == {"RACK-A", "RACK-B"}
    rack = store.racks["RACK-A"]
    assert (rack.w, rack.h) == (16.0, 8.0)
    assert rack.levels == 4
    store.close()


def test_racks_without_calibration_fall_back_to_defaults(tmp_path):
    store = Store(str(tmp_path / "s.db"))
    assert set(store.racks) == {"RACK-A", "RACK-B"}
    assert (store.racks["RACK-A"].x, store.racks["RACK-A"].y) == config.RACK_DEFAULTS["RACK-A"]
    store.close()


def test_state_racks_payload_keys(tmp_path):
    store = Store(str(tmp_path / "s.db"))
    payload = store.racks_payload()
    for r in payload:
        assert set(r.keys()) == {"id", "x", "y", "levels", "w", "h"}
    store.close()


def test_rack_state_defaults_footprint():
    r = RackState(id="RACK-A", x=44.0, y=12.0, levels=4)
    assert (r.w, r.h) == (30.0, 14.0)


def test_calibration_rejects_bad_rack_counts(tmp_path, monkeypatch):
    monkeypatch.setenv("TALLY_CALIBRATION", str(tmp_path / "calibration.json"))
    with pytest.raises(ValueError):
        calibration.save_racks([])
    with pytest.raises(ValueError):
        calibration.save_racks([{"id": f"RACK-{c}", "x": 1, "y": 1, "w": 2, "h": 2} for c in "ABCDE"])


# ---- rack camera shelf lines ----

LINES = {
    "RACK-A": {
        "lines": [
            {"y": 900.0, "x0": 100.0, "x1": 500.0},
            {"y": 700.0, "x0": 100.0, "x1": 500.0},
            {"y": 500.0, "x0": 100.0, "x1": 500.0},
            {"y": 300.0, "x0": 100.0, "x1": 500.0},
        ]
    }
}


def test_rackcam_roundtrip(tmp_path):
    client, _store = make_client(tmp_path)
    with client:
        assert client.get("/calibration/rackcam").json() == {"rackcam": {}}
        r = client.post("/calibration/rackcam", json=LINES)
        assert r.status_code == 200
        assert r.json() == {"rackcam": LINES}
        assert client.get("/calibration/rackcam").json() == {"rackcam": LINES}
    assert calibration.load_rackcam() == LINES


def test_rackcam_validation(tmp_path):
    client, _store = make_client(tmp_path)
    with client:
        # unknown rack
        assert client.post("/calibration/rackcam", json={"RACK-Z": {"lines": [{"y": 1, "x0": 0, "x1": 2}]}}).status_code == 422
        # too many lines
        five = {"RACK-A": {"lines": [{"y": i, "x0": 0, "x1": 2} for i in range(5)]}}
        assert client.post("/calibration/rackcam", json=five).status_code == 422
        # malformed line
        assert client.post("/calibration/rackcam", json={"RACK-A": {"lines": [{"y": 1}]}}).status_code == 422


def test_worker_uses_calibrated_shelf_lines_bottom_first(tmp_path):
    from vision import worker

    store = Store(str(tmp_path / "s.db"))
    app = create_app(store=store, run_tick_loop=False)
    client = TestClient(app)
    with client:
        assert client.post("/calibration/rackcam", json=LINES).status_code == 200
    lines = worker._calibrated_lines()
    assert lines[0] == ("RACK-A", 1, 100.0, 500.0, 900.0)  # bottom line = level 1
    assert lines[3] == ("RACK-A", 4, 100.0, 500.0, 300.0)  # top line = level 4
    # the worker assigns cartons with these lines like any other lines
    obs = worker._rack_observations([(100, 300.0, 280.0, 20.0)], 0.0, lines)
    assert len(obs) == 1
    assert (obs[0].rack, obs[0].level) == ("RACK-A", 4)


def test_worker_shelf_marker_fallback_when_no_lines(tmp_path):
    from vision import worker

    worker._LINE_CACHE = (0.0, [])
    dets = [
        (26, 100.0, 800.0, 30.0),  # RACK-A L1 left
        (27, 400.0, 800.0, 30.0),  # RACK-A L1 right
        (28, 100.0, 500.0, 30.0),  # RACK-A L2 left
        (29, 400.0, 500.0, 30.0),  # RACK-A L2 right
        (100, 250.0, 450.0, 20.0),  # carton between L2 and L1
    ]
    obs = worker._rack_observations(dets, 0.0, worker._calibrated_lines())
    assert len(obs) == 1
    assert (obs[0].rack, obs[0].level) == ("RACK-A", 2)
