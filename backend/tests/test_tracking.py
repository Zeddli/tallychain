from backend.app import tracking
from backend.app.models import CartonState, Observation, TrolleyState


def obs(ts: float, x: float, y: float, marker_id: int = 10) -> Observation:
    return Observation(ts=ts, marker_id=marker_id, x=x, y=y, conf=1.0, source="cctv")


def make_carton(marker_id: int, sku: str, location: str, **kw) -> CartonState:
    return CartonState(
        marker_id=marker_id,
        sku=sku,
        location=location,
        x=kw.get("x", 0.0),
        y=kw.get("y", 0.0),
        last_seen_ts=kw.get("last_seen_ts", 0.0),
        missing=kw.get("missing", False),
        level=kw.get("level"),
    )


def test_first_observation_creates_t1_moving_in_aisle():
    t = tracking.update_trolley(None, obs(0.0, 50.0, 30.0))
    assert t.id == "T1"
    assert (t.x, t.y) == (50.0, 30.0)
    assert t.zone == "AISLE"
    assert t.status == "moving"
    assert t.last_seen_ts == 0.0


def test_same_position_for_21s_becomes_idle():
    t = tracking.update_trolley(None, obs(0.0, 50.0, 30.0))
    t = tracking.update_trolley(t, obs(21.0, 50.0, 30.0))
    t = tracking.tick_trolley(t, 21.0, t.moved_ts)
    assert t.status == "idle"


def test_no_observations_for_11s_becomes_last_seen_keeping_position():
    # Review Focus 1: hidden marker stays on the map, never lost, never (0,0)
    t = tracking.update_trolley(None, obs(0.0, 50.0, 30.0))
    t = tracking.update_trolley(t, obs(5.0, 51.0, 31.0))
    t = tracking.tick_trolley(t, 16.0, t.moved_ts)
    assert t.status == "last_seen"
    assert (t.x, t.y) == (51.0, 31.0)
    assert t.zone == "AISLE"


def test_new_observation_after_last_seen_restores_moving():
    t = tracking.update_trolley(None, obs(0.0, 50.0, 30.0))
    t = tracking.tick_trolley(t, 11.0, t.moved_ts)
    assert t.status == "last_seen"
    t = tracking.update_trolley(t, obs(12.0, 60.0, 35.0))
    assert t.status == "moving"


def test_new_observation_after_last_seen_restores_idle_when_not_moved():
    t = tracking.update_trolley(None, obs(0.0, 50.0, 30.0))
    t = tracking.update_trolley(t, obs(1.0, 50.3, 30.2))  # jitter, not a move
    t = tracking.tick_trolley(t, 12.0, t.moved_ts)
    assert t.status == "last_seen"
    t = tracking.update_trolley(t, obs(13.0, 50.4, 30.1))
    assert t.status == "moving"  # only 13 s since it last moved
    t = tracking.update_trolley(t, obs(25.0, 50.4, 30.1))
    assert t.status == "idle"  # 25 s since it last moved


def test_1cm_jitter_does_not_reset_idle_timer():
    t = tracking.update_trolley(None, obs(0.0, 50.0, 30.0))
    t = tracking.update_trolley(t, obs(21.0, 50.0, 30.0))
    assert t.status == "idle"
    assert t.moved_ts == 0.0
    t = tracking.update_trolley(t, obs(25.0, 50.8, 30.5))  # ~1 cm jitter
    assert t.status == "idle"
    assert t.moved_ts == 0.0


def test_2cm_or_more_move_resets_idle_timer_and_marks_moving():
    t = tracking.update_trolley(None, obs(0.0, 50.0, 30.0))
    t = tracking.update_trolley(t, obs(21.0, 50.0, 30.0))
    assert t.status == "idle"
    t = tracking.update_trolley(t, obs(22.0, 52.5, 30.0))  # 2.5 cm
    assert t.status == "moving"
    assert t.moved_ts == 22.0


def test_contents_counts_non_missing_cartons_by_sku_on_trolley():
    t = TrolleyState(
        id="T1",
        x=50.0,
        y=30.0,
        zone="AISLE",
        status="moving",
        last_seen_ts=0.0,
        contents={},
        task_id=None,
    )
    cartons = {
        101: make_carton(101, "MILO-24", "T1"),
        102: make_carton(102, "MILO-24", "T1"),
        103: make_carton(103, "MILO-24", "T1"),
        130: make_carton(130, "DETTOL-12", "T1"),
        131: make_carton(131, "MILO-24", "FORWARD"),  # not on the trolley
        132: make_carton(132, "MILO-24", "T1", missing=True),  # already gone
    }
    assert tracking.contents(t, cartons) == {"MILO-24": 3, "DETTOL-12": 1}
