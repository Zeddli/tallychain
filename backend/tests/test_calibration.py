"""Table setup: rack calibration without stickers.

POST /calibration/frame keeps the latest camera JPEG in memory (GET
/calibration/snapshot serves it to the /setup page); POST /calibration/racks
persists the drawn racks to calibration.json and installs them in the store.
"""

import pytest
from fastapi.testclient import TestClient

from backend.app import calibration, config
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


def test_calibration_racks_applied_at_startup(tmp_path, monkeypatch):
    monkeypatch.setenv("TALLY_CALIBRATION", str(tmp_path / "calibration.json"))
    calibration.save_racks(RACKS)
    store = Store(str(tmp_path / "s.db"))
    app = create_app(store=store, run_tick_loop=False)
    client = TestClient(app)
    with client:
        state = client.get("/state").json()
    racks = {r["id"]: r for r in state["racks"]}
    assert (racks["RACK-A"]["x"], racks["RACK-A"]["y"]) == (44.0, 12.0)
    assert racks["RACK-A"]["w"] == 16.0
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
