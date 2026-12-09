from backend.app import cartons
from backend.app.models import CartonState, Observation, RackState, TrolleyState
from backend.app.store import Store


def cctv(ts: float, marker_id: int, x: float, y: float) -> Observation:
    return Observation(ts=ts, marker_id=marker_id, x=x, y=y, conf=1.0, source="cctv")


def rackcam(ts: float, marker_id: int, rack: str, level: int) -> Observation:
    return Observation(
        ts=ts, marker_id=marker_id, x=0, y=0, conf=1.0, source="rackcam",
        rack=rack, level=level,
    )


def trolley(tid: str, x: float, y: float) -> TrolleyState:
    return TrolleyState(
        id=tid, x=x, y=y, status="moving", last_seen_ts=0.0,
        contents={}, task_id=None,
    )


RACKS = {
    "RACK-A": RackState(id="RACK-A", x=44.0, y=12.0, levels=3),
    "RACK-B": RackState(id="RACK-B", x=12.0, y=12.0, levels=3),
}


def test_boundary_flap_produces_zero_moves():
    # Review Focus 6: a carton straddling the rack-radius edge must not flip
    # or emit moves (positions alternate just inside and outside RACK-A).
    obs_list = []
    for i in range(11):  # ts 0.0 .. 5.0, every 0.5 s
        x = 53.5 if i % 2 == 0 else 54.5  # 9.5 / 10.5 cm from RACK-A at (44,12)
        obs_list.append(cctv(0.5 * i, 101, x, 12.0))
    states, events = cartons.update({}, obs_list, {}, RACKS)
    assert events == []
    assert states[101].location == "RACK-A"  # stuck at its first confirmed location


def test_fresh_cctv_trolley_reading_beats_rackcam():
    # Review Focus: a trolley parked in front of the rack must not have its
    # cartons pulled back onto a shelf.
    trolleys = {"T1": trolley("T1", 60.0, 40.0)}
    states, _ = cartons.update({}, [cctv(0.0, 101, 62.0, 41.0)], trolleys)
    assert states[101].location == "T1"
    states, _ = cartons.update(states, [rackcam(1.0, 101, "RACK-A", 1)], trolleys)
    assert states[101].location == "T1"
    assert states[101].level is None


def test_rackcam_assigns_rack_and_level_with_rack_position_coords():
    states, _ = cartons.update({}, [rackcam(0.0, 101, "RACK-A", 2)], {}, RACKS)
    c = states[101]
    assert c.location == "RACK-A"
    assert c.level == 2
    assert (c.x, c.y) == (44.0, 12.0)  # the rack's position


def test_move_rack_to_trolley_reports_level_in_src_and_resets_level():
    trolleys = {"T1": trolley("T1", 60.0, 40.0)}
    states, _ = cartons.update({}, [rackcam(0.0, 101, "RACK-A", 2)], {}, RACKS)
    obs_list = [cctv(1.0, 101, 61.0, 41.0), cctv(1.5, 101, 61.0, 41.0), cctv(2.0, 101, 61.0, 41.0)]
    states, events = cartons.update(states, obs_list, trolleys, RACKS)
    assert len(events) == 1
    ev = events[0]
    assert ev["type"] == "move"
    assert ev["marker_id"] == 101
    assert ev["sku"] == "MILO-24"
    assert ev["src"] == "RACK-A/L2"
    assert ev["dst"] == "T1"
    assert ev["ts"] == 2.0
    assert states[101].location == "T1"
    assert states[101].level is None


def test_first_cctv_sighting_on_the_floor():
    states, events = cartons.update({}, [cctv(0.0, 101, 90.0, 60.0)], {}, RACKS)
    assert states[101].location == "FLOOR"
    assert (states[101].x, states[101].y) == (90.0, 60.0)
    assert events == []


def test_move_floor_to_trolley_within_radius():
    trolleys = {"T1": trolley("T1", 60.0, 40.0)}
    states, _ = cartons.update({}, [cctv(0.0, 101, 90.0, 60.0)], {}, RACKS)
    obs_list = [cctv(0.5 + 0.5 * i, 101, 62.0, 41.0) for i in range(3)]
    states, events = cartons.update(states, obs_list, trolleys, RACKS)
    assert states[101].location == "T1"
    assert len(events) == 1
    assert events[0]["src"] == "FLOOR"  # no level -> plain location
    assert events[0]["dst"] == "T1"


def test_move_trolley_to_floor():
    trolleys = {"T1": trolley("T1", 60.0, 40.0)}
    states, _ = cartons.update({}, [cctv(0.0, 101, 62.0, 41.0)], trolleys, RACKS)
    assert states[101].location == "T1"
    obs_list = [cctv(0.5 * i, 101, 90.0, 60.0) for i in range(3)]
    states, events = cartons.update(states, obs_list, trolleys, RACKS)
    assert states[101].location == "FLOOR"
    assert len(events) == 1
    assert events[0]["src"] == "T1"
    assert events[0]["dst"] == "FLOOR"


def test_move_rack_to_rack_clears_level():
    states, _ = cartons.update({}, [rackcam(0.0, 101, "RACK-B", 1)], {}, RACKS)
    obs_list = [cctv(0.5 * i, 101, 45.0, 14.0) for i in range(3)]  # inside RACK-A
    states, events = cartons.update(states, obs_list, {}, RACKS)
    assert states[101].location == "RACK-A"
    assert states[101].level is None
    assert events[0]["src"] == "RACK-B/L1"
    assert events[0]["dst"] == "RACK-A"


def test_no_missing_alert_when_location_count_unchanged():
    # Review Focus 2: a carton hidden under a stack must not be flagged.
    states = {
        101: CartonState(
            marker_id=101, sku="MILO-24", location="RACK-A", x=44.0, y=12.0,
            last_seen_ts=0.0, missing=False, count_at_seen=2,
        )
    }
    alerts = cartons.find_missing(states, 16.0, {"RACK-A": 2})
    assert alerts == []
    assert states[101].missing is False


def test_missing_alert_names_the_trolley_and_nearest_rack():
    trolleys = {"T2": trolley("T2", 58.0, 34.0)}  # 26.2 cm from RACK-A (44,12)
    states = {
        101: CartonState(
            marker_id=101, sku="MILO-24", location="T2", x=58.0, y=34.0,
            last_seen_ts=0.0, missing=False, count_at_seen=2,
        )
    }
    alerts = cartons.find_missing(states, 16.0, {"T2": 1}, trolleys, RACKS)
    assert len(alerts) == 1
    a = alerts[0]
    assert a.kind == "missing"
    assert a.rm_at_risk == 96.0
    assert a.text == "1 × MILO-24 missing from T2 near Rack A"
    assert a.location == "T2"
    assert states[101].missing is True


def test_missing_alert_without_a_rack_nearby_has_no_suffix():
    trolleys = {"T2": trolley("T2", 100.0, 60.0)}  # far from both racks
    states = {
        101: CartonState(
            marker_id=101, sku="MILO-24", location="T2", x=100.0, y=60.0,
            last_seen_ts=0.0, missing=False, count_at_seen=2,
        )
    }
    alerts = cartons.find_missing(states, 16.0, {"T2": 1}, trolleys, RACKS)
    assert alerts[0].text == "1 × MILO-24 missing from T2"


def test_missing_alert_on_the_floor():
    states = {
        101: CartonState(
            marker_id=101, sku="MILO-24", location="FLOOR", x=50.0, y=20.0,
            last_seen_ts=0.0, missing=False, count_at_seen=2,
        )
    }
    alerts = cartons.find_missing(states, 16.0, {"FLOOR": 1}, {}, RACKS)
    assert alerts[0].text == "1 × MILO-24 missing from the floor near Rack A"


def test_no_missing_alert_before_missing_after_s():
    states = {
        101: CartonState(
            marker_id=101, sku="MILO-24", location="RACK-A", x=44.0, y=12.0,
            last_seen_ts=0.0, missing=False, count_at_seen=2,
        )
    }
    alerts = cartons.find_missing(states, 10.0, {"RACK-A": 1})
    assert alerts == []


def test_duplicate_observations_in_one_batch_give_one_state():
    # Review Focus 3 (backend side): the same marker twice in one batch.
    states, _ = cartons.update(
        {}, [cctv(0.0, 101, 90.0, 60.0), cctv(0.5, 101, 90.0, 60.0)], {}, RACKS
    )
    assert len(states) == 1
    assert states[101].marker_id == 101


def test_seen_again_clears_missing():
    trolleys = {"T2": trolley("T2", 100.0, 60.0)}
    states = {
        101: CartonState(
            marker_id=101, sku="MILO-24", location="T2", x=100.0, y=60.0,
            last_seen_ts=0.0, missing=True, count_at_seen=2,
        )
    }
    states, _ = cartons.update(states, [cctv(20.0, 101, 101.0, 61.0)], trolleys, RACKS)
    assert states[101].missing is False
    assert states[101].last_seen_ts == 20.0


def test_store_wires_carton_updates_and_move_events(tmp_path, monkeypatch):
    # camera-driven mode (scan demo mode never moves cartons from the camera)
    from backend.app import config

    monkeypatch.setattr(config, "CARTON_MOVES_FROM_CAMERA", True)
    store = Store(str(tmp_path / "t.db"))
    store.trolleys["T1"] = trolley("T1", 60.0, 40.0)
    store.add_observations([cctv(0.0, 101, 90.0, 60.0)])
    assert store.cartons[101].location == "FLOOR"
    store.add_observations(
        [cctv(1.0, 101, 61.0, 41.0), cctv(1.5, 101, 61.0, 41.0), cctv(2.0, 101, 61.0, 41.0)]
    )
    assert store.cartons[101].location == "T1"
    assert len(store.events) == 1
    assert store.events[0]["type"] == "move"
    assert store.events[0]["dst"] == "T1"
    assert store.trolleys["T1"].contents == {"MILO-24": 1}
    store.close()
