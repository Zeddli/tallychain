from backend.app import cartons
from backend.app.models import CartonState, Observation, TrolleyState
from backend.app.store import Store


def cctv(ts: float, marker_id: int, x: float, y: float) -> Observation:
    return Observation(ts=ts, marker_id=marker_id, x=x, y=y, conf=1.0, source="cctv")


def rackcam(ts: float, marker_id: int, rack: str, level: int) -> Observation:
    return Observation(
        ts=ts, marker_id=marker_id, x=0, y=0, conf=1.0, source="rackcam",
        rack=rack, level=level,
    )


def trolley(tid: str, x: float, y: float, zone: str) -> TrolleyState:
    return TrolleyState(
        id=tid, x=x, y=y, zone=zone, status="moving", last_seen_ts=0.0,
        contents={}, task_id=None,
    )


def test_boundary_flap_produces_zero_moves():
    # Review Focus 6: a carton on a zone boundary must not flip or emit moves.
    obs_list = []
    for i in range(11):  # ts 0.0 .. 5.0, every 0.5 s
        x = 23.5 if i % 2 == 0 else 24.5  # straddles RESERVE/FORWARD boundary
        obs_list.append(cctv(0.5 * i, 101, x, 20.0))
    states, events = cartons.update({}, obs_list, {})
    assert events == []
    assert states[101].location == "RESERVE"  # stuck at its first confirmed location


def test_fresh_cctv_trolley_reading_beats_rackcam():
    # Review Focus: a trolley parked in front of the rack must not have its
    # cartons pulled back onto a shelf.
    trolleys = {"T1": trolley("T1", 60.0, 40.0, "AISLE")}
    states, _ = cartons.update({}, [cctv(0.0, 101, 62.0, 41.0)], trolleys)
    assert states[101].location == "T1"
    states, _ = cartons.update(states, [rackcam(1.0, 101, "FORWARD", 1)], trolleys)
    assert states[101].location == "T1"
    assert states[101].level is None


def test_rackcam_assigns_zone_and_level_with_zone_centre_coords():
    states, _ = cartons.update({}, [rackcam(0.0, 101, "FORWARD", 2)], {})
    c = states[101]
    assert c.location == "FORWARD"
    assert c.level == 2
    assert (c.x, c.y) != (0, 0)
    assert (c.x, c.y) == (36.0, 37.5)  # centre of the FORWARD zone


def test_move_rack_to_trolley_reports_level_in_src_and_resets_level():
    trolleys = {"T1": trolley("T1", 60.0, 40.0, "AISLE")}
    states, _ = cartons.update({}, [rackcam(0.0, 101, "FORWARD", 2)], {})
    obs_list = [cctv(1.0, 101, 61.0, 41.0), cctv(1.5, 101, 61.0, 41.0), cctv(2.0, 101, 61.0, 41.0)]
    states, events = cartons.update(states, obs_list, trolleys)
    assert len(events) == 1
    ev = events[0]
    assert ev["type"] == "move"
    assert ev["marker_id"] == 101
    assert ev["sku"] == "MILO-24"
    assert ev["src"] == "FORWARD/L2"
    assert ev["dst"] == "T1"
    assert ev["ts"] == 2.0
    assert states[101].location == "T1"
    assert states[101].level is None


def test_first_cctv_sighting_in_zone():
    states, events = cartons.update({}, [cctv(0.0, 101, 30.0, 20.0)], {})
    assert states[101].location == "FORWARD"
    assert events == []


def test_move_zone_to_trolley_within_radius():
    trolleys = {"T1": trolley("T1", 60.0, 40.0, "AISLE")}
    states, _ = cartons.update({}, [cctv(0.0, 101, 30.0, 20.0)], {})
    obs_list = [cctv(0.5 + 0.5 * i, 101, 62.0, 41.0) for i in range(3)]
    states, events = cartons.update(states, obs_list, trolleys)
    assert states[101].location == "T1"
    assert len(events) == 1
    assert events[0]["src"] == "FORWARD"  # no level -> plain location
    assert events[0]["dst"] == "T1"


def test_move_trolley_to_zone():
    trolleys = {"T1": trolley("T1", 60.0, 40.0, "AISLE")}
    states, _ = cartons.update({}, [cctv(0.0, 101, 62.0, 41.0)], trolleys)
    assert states[101].location == "T1"
    obs_list = [cctv(0.5 * i, 101, 90.0, 37.0) for i in range(3)]
    states, events = cartons.update(states, obs_list, trolleys)
    assert states[101].location == "STAGING"
    assert len(events) == 1
    assert events[0]["src"] == "T1"
    assert events[0]["dst"] == "STAGING"


def test_no_missing_alert_when_location_count_unchanged():
    # Review Focus 2: a carton hidden under a stack must not be flagged.
    states = {
        101: CartonState(
            marker_id=101, sku="MILO-24", location="FORWARD", x=36.0, y=37.5,
            last_seen_ts=0.0, missing=False, count_at_seen=2,
        )
    }
    alerts = cartons.find_missing(states, 16.0, {"FORWARD": 2})
    assert alerts == []
    assert states[101].missing is False


def test_missing_alert_when_count_dropped():
    trolleys = {"T2": trolley("T2", 90.0, 37.0, "STAGING")}
    states = {
        101: CartonState(
            marker_id=101, sku="MILO-24", location="T2", x=60.0, y=40.0,
            last_seen_ts=0.0, missing=False, count_at_seen=2,
        )
    }
    alerts = cartons.find_missing(states, 16.0, {"T2": 1}, trolleys)
    assert len(alerts) == 1
    a = alerts[0]
    assert a.kind == "missing"
    assert a.rm_at_risk == 96.0
    assert a.text == "1 × MILO-24 missing between T2 and STAGING"
    assert a.location == "T2"
    assert states[101].missing is True


def test_no_missing_alert_before_missing_after_s():
    states = {
        101: CartonState(
            marker_id=101, sku="MILO-24", location="FORWARD", x=36.0, y=37.5,
            last_seen_ts=0.0, missing=False, count_at_seen=2,
        )
    }
    alerts = cartons.find_missing(states, 10.0, {"FORWARD": 1})
    assert alerts == []


def test_duplicate_observations_in_one_batch_give_one_state():
    # Review Focus 3 (backend side): the same marker twice in one batch.
    states, _ = cartons.update(
        {}, [cctv(0.0, 101, 30.0, 20.0), cctv(0.5, 101, 30.0, 20.0)], {}
    )
    assert len(states) == 1
    assert states[101].marker_id == 101


def test_seen_again_clears_missing():
    trolleys = {"T2": trolley("T2", 90.0, 37.0, "STAGING")}
    states = {
        101: CartonState(
            marker_id=101, sku="MILO-24", location="T2", x=60.0, y=40.0,
            last_seen_ts=0.0, missing=True, count_at_seen=2,
        )
    }
    states, _ = cartons.update(states, [cctv(20.0, 101, 91.0, 38.0)], trolleys)
    assert states[101].missing is False
    assert states[101].last_seen_ts == 20.0


def test_store_wires_carton_updates_and_move_events(tmp_path):
    store = Store(str(tmp_path / "t.db"))
    trolleys = {"T1": trolley("T1", 60.0, 40.0, "AISLE")}
    store.trolleys["T1"] = trolleys["T1"]
    store.add_observations([cctv(0.0, 101, 30.0, 20.0)])
    assert store.cartons[101].location == "FORWARD"
    store.add_observations(
        [cctv(1.0, 101, 61.0, 41.0), cctv(1.5, 101, 61.0, 41.0), cctv(2.0, 101, 61.0, 41.0)]
    )
    assert store.cartons[101].location == "T1"
    assert len(store.events) == 1
    assert store.events[0]["type"] == "move"
    assert store.events[0]["dst"] == "T1"
    assert store.trolleys["T1"].contents == {"MILO-24": 1}
    store.close()
