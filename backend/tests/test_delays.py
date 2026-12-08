"""Task 6b: delay detection tests (written before implementation).

Delay rules, each one Alert(kind="delay"):
1. Stalled transfer: >= 1 carton, idle, zone AISLE, idle >= STALL_AFTER_S.
2. Late task: accepted and now - accepted_ts > TASK_ETA_S.
3. Staging dwell: >= 1 carton, idle in STAGING >= STALL_AFTER_S.
"""

from backend.app.delays import find_delays
from backend.app.models import Task, TrolleyState

NOW = 1000.0


def trolley(tid, zone, status="idle", contents=None, moved_ts=None, x=60.0, y=30.0):
    return TrolleyState(
        id=tid,
        x=x,
        y=y,
        zone=zone,
        status=status,
        last_seen_ts=NOW,
        contents=contents or {},
        task_id=None,
        moved_ts=moved_ts if moved_ts is not None else NOW - 31.0,
    )


def test_stalled_trolley_with_cartons_alerts():
    t2 = trolley("T2", "AISLE", contents={"MILO-24": 6})
    alerts = find_delays({"T2": t2}, {}, NOW)
    assert len(alerts) == 1
    a = alerts[0]
    assert a.kind == "delay"
    assert "T2" in a.text
    assert "AISLE" in a.text
    assert a.rm_at_risk == 576.0  # 6 x RM 96


def test_empty_idle_trolley_in_aisle_does_not_alert():
    t2 = trolley("T2", "AISLE", contents={})
    assert find_delays({"T2": t2}, {}, NOW) == []


def test_recently_arrived_trolley_does_not_alert():
    # idle for only 10 s < STALL_AFTER_S
    t2 = trolley("T2", "AISLE", contents={"MILO-24": 6}, moved_ts=NOW - 10.0)
    assert find_delays({"T2": t2}, {}, NOW) == []


def test_late_accepted_task_alerts():
    task = Task(
        id="task-1",
        ts=NOW - 200.0,
        kind="fetch",
        sku="MILO-24",
        qty=8,
        src="T3",
        dst="FORWARD",
        status="accepted",
        accepted_ts=NOW - 91.0,
    )
    alerts = find_delays({}, {"task-1": task}, NOW)
    assert len(alerts) == 1
    a = alerts[0]
    assert a.kind == "delay"
    assert "late" in a.text
    assert a.rm_at_risk == 768.0  # 8 x RM 96


def test_open_or_done_task_never_late():
    task = Task(
        id="task-1", ts=0.0, kind="fetch", sku="MILO-24", qty=8, src="T3", dst="FORWARD",
        status="open", accepted_ts=None,
    )
    assert find_delays({}, {"task-1": task}, NOW) == []


def test_staging_dwell_alerts():
    t1 = trolley("T1", "STAGING", contents={"MILO-24": 6}, moved_ts=NOW - 40.0)
    alerts = find_delays({"T1": t1}, {}, NOW)
    assert len(alerts) == 1
    assert "STAGING" in alerts[0].text


def test_moving_trolley_does_not_alert():
    t2 = trolley("T2", "AISLE", status="moving", contents={"MILO-24": 6})
    assert find_delays({"T2": t2}, {}, NOW) == []


def test_idle_trolley_in_reserve_does_not_alert():
    # returned overflow parked in RESERVE: hidden stock, not a stalled transfer
    t3 = trolley("T3", "RESERVE", contents={"MILO-24": 8})
    assert find_delays({"T3": t3}, {}, NOW) == []
