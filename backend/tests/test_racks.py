"""Rack model tests: config mapping, racks from /calibration/racks (no
stickers), racks in /state, and cctv rack assignment via RACK_RADIUS_CM."""

import math

from backend.app import cartons, config
from backend.app.models import Observation, RackState
from backend.app.store import Store, default_racks


def cctv(ts: float, marker_id: int, x: float, y: float) -> Observation:
    return Observation(ts=ts, marker_id=marker_id, x=x, y=y, conf=1.0, source="cctv")


def rack_obs(ts: float, marker_id: int, x: float, y: float) -> Observation:
    return Observation(ts=ts, marker_id=marker_id, x=x, y=y, conf=1.0, source="cctv")


def test_shelf_markers_map_to_two_racks():
    # optional fallback for the rack camera when no lines are calibrated
    assert config.SHELF_MARKERS[26] == (config.RACK_A, 1, "left")
    assert config.SHELF_MARKERS[31] == (config.RACK_A, 3, "right")
    assert config.RACK_A == "RACK-A"
    assert config.RACK_B == "RACK-B"
    assert config.rack_display(config.RACK_A) == "Rack A"


def test_rack_display_for_calibrated_letters():
    assert config.rack_display("RACK-C") == "Rack C"
    assert config.rack_display("RACK-D") == "Rack D"
    assert config.rack_display("T1") == "T1"


def test_no_zones_in_config():
    assert not hasattr(config, "ZONES")
    assert config.RACK_DEFAULTS[config.RACK_A] != config.RACK_DEFAULTS[config.RACK_B]


def test_sku_milo():
    assert config.sku_of(100) == "MILO-24"


def test_sku_pampers():
    assert config.sku_of(249) == "PAMPERS-4"


def test_sku_none_for_trolley_marker():
    assert config.sku_of(11) is None


def test_sku_ranges_cover_all_carton_ids():
    assert len(config.SKU_RANGES) == 5
    assert config.SKU_RANGES[0][0] == 100 and config.SKU_RANGES[-1][1] == 249


def test_marker_sizes_for_table_setup():
    assert config.CARTON_MARKER_CM == 1.0
    assert config.TROLLEY_MARKER_CM == 1.8


def test_default_racks_fall_back_to_config():
    racks = default_racks()
    assert set(racks) == {"RACK-A", "RACK-B"}
    for r in racks.values():
        assert r.levels == config.RACK_LEVELS == 4
        assert (r.x, r.y) == config.RACK_DEFAULTS[r.id]


def test_cctv_carton_within_rack_radius_is_on_the_rack(tmp_path, monkeypatch):
    # camera-driven mode (scan demo mode never moves cartons from the camera)
    monkeypatch.setattr(config, "CARTON_MOVES_FROM_CAMERA", True)
    store = Store(str(tmp_path / "r.db"))
    # carton 10 cm ring: exactly at the rack position
    store.add_observations([cctv(0.0, 100, config.RACK_DEFAULTS["RACK-A"][0] + 3.0, config.RACK_DEFAULTS["RACK-A"][1] + 3.0)])
    assert store.cartons[100].location == "RACK-A"
    assert store.cartons[100].level is None  # level only comes from the rack camera
    store.close()


def test_cctv_carton_far_from_everything_is_on_the_floor(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "CARTON_MOVES_FROM_CAMERA", True)
    store = Store(str(tmp_path / "r.db"))
    store.add_observations([cctv(0.0, 100, 90.0, 60.0)])
    c = store.cartons[100]
    assert c.location == "FLOOR"
    assert (c.x, c.y) == (90.0, 60.0)
    store.close()


def test_cctv_carton_at_rack_edge_stays_on_the_rack():
    racks = {"RACK-A": RackState(id="RACK-A", x=44.0, y=12.0, levels=4)}
    assert cartons.locate(44.0 + config.RACK_RADIUS_CM, 12.0, {}, racks) == "RACK-A"
    assert cartons.locate(44.0 + config.RACK_RADIUS_CM + 0.1, 12.0, {}, racks) == "FLOOR"


def test_rackcam_carton_gets_rack_position(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "CARTON_MOVES_FROM_CAMERA", True)
    store = Store(str(tmp_path / "r.db"))
    store.add_observations(
        [Observation(ts=0.0, marker_id=100, x=0, y=0, conf=1.0, source="rackcam", rack="RACK-A", level=2)]
    )
    c = store.cartons[100]
    assert c.location == "RACK-A"
    assert c.level == 2
    assert (c.x, c.y) == config.RACK_DEFAULTS["RACK-A"]
    store.close()


def test_state_exposes_racks(tmp_path):
    store = Store(str(tmp_path / "r.db"))
    payload = store.racks_payload()
    assert {r["id"] for r in payload} == {"RACK-A", "RACK-B"}
    for r in payload:
        assert set(r.keys()) == {"id", "x", "y", "levels", "w", "h"}
    store.close()
