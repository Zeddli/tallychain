"""Rack model tests: config mapping, live rack positions from the overhead
camera, racks in /state, and cctv rack assignment via RACK_RADIUS_CM."""

import math

from backend.app import cartons, config
from backend.app.models import Observation, RackState
from backend.app.store import Store, default_racks


def cctv(ts: float, marker_id: int, x: float, y: float) -> Observation:
    return Observation(ts=ts, marker_id=marker_id, x=x, y=y, conf=1.0, source="cctv")


def rack_obs(ts: float, marker_id: int, x: float, y: float) -> Observation:
    return Observation(ts=ts, marker_id=marker_id, x=x, y=y, conf=1.0, source="cctv")


def test_shelf_markers_map_to_two_racks():
    # 26-31 = Rack A levels 1-3; 20-25 = Rack B levels 1-3
    assert config.SHELF_MARKERS[26] == (config.RACK_A, 1, "left")
    assert config.SHELF_MARKERS[31] == (config.RACK_A, 3, "right")
    assert config.RACK_A == "RACK-A"
    assert config.RACK_B == "RACK-B"
    assert config.rack_display(config.RACK_A) == "Rack A"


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


def test_default_racks_fall_back_to_config():
    racks = default_racks()
    assert set(racks) == {"RACK-A", "RACK-B"}
    for r in racks.values():
        assert r.levels == config.RACK_LEVELS
        assert (r.x, r.y) == config.RACK_DEFAULTS[r.id]


def test_store_updates_rack_position_from_shelf_markers(tmp_path):
    store = Store(str(tmp_path / "r.db"))
    assert (store.racks["RACK-A"].x, store.racks["RACK-A"].y) == config.RACK_DEFAULTS["RACK-A"]
    # the overhead camera sees Rack A's six shelf markers, shifted +5 x
    marker_pos = {
        26: (45.0, 8.0),
        27: (53.0, 8.0),
        28: (45.0, 12.0),
        29: (53.0, 12.0),
        30: (45.0, 16.0),
        31: (53.0, 16.0),
    }
    store.add_observations([cctv(0.0, mid, x, y) for mid, (x, y) in marker_pos.items()])
    r = store.racks["RACK-A"]
    assert (r.x, r.y) == (49.0, 12.0)  # mean of the markers
    assert r.levels == 3
    # Rack B untouched (no markers seen)
    assert (store.racks["RACK-B"].x, store.racks["RACK-B"].y) == config.RACK_DEFAULTS["RACK-B"]
    store.close()


def test_cctv_carton_within_rack_radius_is_on_the_rack(tmp_path):
    store = Store(str(tmp_path / "r.db"))
    # carton 10 cm ring: exactly at the rack position
    store.add_observations([cctv(0.0, 100, config.RACK_DEFAULTS["RACK-A"][0] + 3.0, config.RACK_DEFAULTS["RACK-A"][1] + 3.0)])
    assert store.cartons[100].location == "RACK-A"
    assert store.cartons[100].level is None  # level only comes from the rack camera
    store.close()


def test_cctv_carton_far_from_everything_is_on_the_floor(tmp_path):
    store = Store(str(tmp_path / "r.db"))
    store.add_observations([cctv(0.0, 100, 90.0, 60.0)])
    c = store.cartons[100]
    assert c.location == "FLOOR"
    assert (c.x, c.y) == (90.0, 60.0)
    store.close()


def test_cctv_carton_at_rack_edge_stays_on_the_rack():
    racks = {"RACK-A": RackState(id="RACK-A", x=44.0, y=12.0, levels=3)}
    assert cartons.locate(44.0 + config.RACK_RADIUS_CM, 12.0, {}, racks) == "RACK-A"
    assert cartons.locate(44.0 + config.RACK_RADIUS_CM + 0.1, 12.0, {}, racks) == "FLOOR"


def test_rackcam_carton_gets_rack_position(tmp_path):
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
        assert set(r.keys()) == {"id", "x", "y", "levels"}
    store.close()
