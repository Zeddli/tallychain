"""Task 6b: delay detection tests (updated for the rack model).

Delay rules, each one Alert(kind="delay"):
1. Stalled transfer: >= 1 carton, idle >= STALL_AFTER_S, anywhere on the
   floor. Text names the nearest rack within NEAR_RACK_CM ("near Rack A"),
   else "on the floor".
2. Late task: accepted and now - accepted_ts > TASK_ETA_S.

The old staging-dwell rule is gone (no zones).
"""

from backend.app.delays import find_delays
from backend.app.models import RackState, Task, TrolleyState

NOW = 1000.0

RACKS = {
    "RACK-A": RackState(id="RACK-A", x=44.0, y=12.0, levels=3),
    "RACK-B": RackState(id="RACK-B", x=12.0, y=12.0, levels=3),
}


def trolley(tid, status="idle", contents=None, moved_ts=None, x=60.0, y=30.0):
    return TrolleyState(
        id=tid,
        x=x,
        y=y,
        status=status,
        last_seen_ts=NOW,
        contents=contents or {},
        task_id=None,
        moved_ts=moved_ts if moved_ts is not None else NOW - 31.0,
    )


def test_stalled_loaded_trolley_anywhere_alerts():
    t2 = trolley("T2", contents={"MILO-24": 6}, x=100.0, y=60.0)  # far from both racks
    alerts = find_delays({"T2": t2}, {}, NOW, RACKS)
    assert len(alerts) == 1
    a = alerts[0]
    assert a.kind == "delay"
    assert a.text == "T2 stalled for 31 s with 6 cartons on the floor"
    assert a.rm_at_risk == 576.0  # 6 x RM 96


def test_stalled_trolley_near_a_rack_names_it():
    t2 = trolley("T2", contents={"MILO-24": 6}, x=58.0, y=34.0)  # 26 cm from Rack A
    alerts = find_delays({"T2": t2}, {}, NOW, RACKS)
    assert alerts[0].text == "T2 stalled for 31 s with 6 cartons near Rack A"


def test_empty_idle_trolley_does_not_alert():
    t2 = trolley("T2", contents={})
    assert find_delays({"T2": t2}, {}, NOW, RACKS) == []


def test_recently_arrived_trolley_does_not_alert():
    # idle for only 10 s < STALL_AFTER_S
    t2 = trolley("T2", contents={"MILO-24": 6}, moved_ts=NOW - 10.0)
    assert find_delays({"T2": t2}, {}, NOW, RACKS) == []


def test_late_accepted_task_alerts():
    task = Task(
        id="task-1",
        ts=NOW - 200.0,
        kind="fetch",
        sku="MILO-24",
        qty=8,
        src="T3",
        dst="RACK-A",
        status="accepted",
        accepted_ts=NOW - 91.0,
    )
    alerts = find_delays({}, {"task-1": task}, NOW, RACKS)
    assert len(alerts) == 1
    a = alerts[0]
    assert a.kind == "delay"
    assert "late" in a.text
    assert a.rm_at_risk == 768.0  # 8 x RM 96


def test_open_or_done_task_never_late():
    task = Task(
        id="task-1", ts=0.0, kind="fetch", sku="MILO-24", qty=8, src="T3", dst="RACK-A",
        status="open", accepted_ts=None,
    )
    assert find_delays({}, {"task-1": task}, NOW, RACKS) == []


def test_parked_trolley_at_the_old_staging_spot_now_alerts():
    # no zones: a loaded trolley parked anywhere for 30 s is stalled
    t1 = trolley("T1", contents={"MILO-24": 6}, x=90.0, y=46.0, moved_ts=NOW - 40.0)
    alerts = find_delays({"T1": t1}, {}, NOW, RACKS)
    assert len(alerts) == 1


def test_moving_trolley_does_not_alert():
    t2 = trolley("T2", status="moving", contents={"MILO-24": 6})
    assert find_delays({"T2": t2}, {}, NOW, RACKS) == []
