"""Task 6b: rebalance/replenish strategy tests (updated for the rack model).

Strategy rules in priority order (Review Focus 7 = in-flight stock counts):
1. RACK-A (sku) with minutes_left < RUNOUT_ALERT_MIN: shortfall =
   ceil(rate x COVER_MIN) - stock, minus the in-flight qty of every open or
   accepted fetch/move/reorder task for the same sku with dst RACK-A; then
   skip any action whose kind, sku, src, dst match an open or accepted task.
2. Stalled trolley -> a check task for the trolley.
3. Rebalance: keep TARGET_EMPTY_TROLLEYS_NEAR_RACK_A idle empty trolleys
   within NEAR_RACK_CM of Rack A; pull the nearest idle empty trolley from
   farther away when the target is not met.
"""

import math
from backend.app import config

from backend.app.strategy import plan, score
from backend.app.models import RackState, Task, TrolleyState

SKU = "MILO-24"

RACKS = {
    "RACK-A": RackState(id="RACK-A", x=44.0, y=12.0, levels=3),
    "RACK-B": RackState(id="RACK-B", x=12.0, y=12.0, levels=3),
}


def trolley(tid, status="idle", contents=None, x=60.0, y=30.0, moved_ts=0.0):
    return TrolleyState(
        id=tid,
        x=x,
        y=y,
        status=status,
        last_seen_ts=0.0,
        contents=contents or {},
        task_id=None,
        moved_ts=moved_ts,
    )


def base_world():
    """Rack A MILO stock 4, rate 1.0/min, idle T3 holding 8 MILO, rack B 10."""
    trolleys = {"T3": trolley("T3", contents={SKU: 8}, x=12.0, y=20.0)}
    stock_by = {(SKU, "RACK-A"): 4, (SKU, "RACK-B"): 10}
    rates = {(SKU, "RACK-A"): 1.0}
    return trolleys, stock_by, rates


def test_plan_fetch_move_reorder_in_order():
    trolleys, stock_by, rates = base_world()
    p = plan(trolleys, stock_by, rates, {}, now=0.0, racks=RACKS)
    kinds = [(t.kind, t.src, t.qty) for t in p.actions]
    # shortfall = 30 - 4 = 26; 8 fetched, then rack B 10 - floor 2 = 8, then 10 to reorder
    assert kinds == [
        ("fetch", "T3", 8),
        ("move", "RACK-B", 8),
        ("reorder", "SUPPLIER", 10),
    ]
    assert p.actions[0].dst == "RACK-A"
    assert len(p.reasons) == len(p.actions)
    assert any("T3" in r for r in p.reasons)


def test_move_reason_names_rack_b_in_words():
    trolleys, stock_by, rates = base_world()
    p = plan(trolleys, stock_by, rates, {}, now=0.0, racks=RACKS)
    moves = [t for t in p.actions if t.kind == "move"]
    assert any("Rack B" in r for r in p.reasons)  # display name, not the id
    assert moves[0].dst == "RACK-A"


def test_score_improves_after_plan():
    trolleys, stock_by, rates = base_world()
    p = plan(trolleys, stock_by, rates, {}, now=0.0, racks=RACKS)
    assert p.score_before["stockout_risk_min"] > p.score_after["stockout_risk_min"]
    assert p.score_after["stockout_risk_min"] < 26.0  # 4 stock -> 26 min unmet before


def test_score_keys_present():
    s = score({(SKU, "RACK-A"): 4}, {(SKU, "RACK-A"): 1.0}, {})
    assert set(s.keys()) == {"stockout_risk_min", "rm_at_risk", "idle_loaded_trolleys"}


def test_score_ignores_other_racks():
    s = score({(SKU, "RACK-B"): 40}, {(SKU, "RACK-B"): 1.0}, {})
    assert s["stockout_risk_min"] == 0.0


def test_no_second_plan_while_tasks_open():
    trolleys, stock_by, rates = base_world()
    first = plan(trolleys, stock_by, rates, {}, now=0.0, racks=RACKS)
    open_tasks = {t.id: t for t in first.actions}
    second = plan(trolleys, stock_by, rates, open_tasks, now=1.0, racks=RACKS)
    assert [t.kind for t in second.actions if t.kind in ("fetch", "move", "reorder")] == []


def test_no_second_fetch_from_same_trolley_when_rate_rises():
    trolleys, stock_by, _ = base_world()
    fetch = Task(
        id="fetch:MILO-24:T3->RACK-A", ts=0.0, kind="fetch", sku=SKU, qty=8,
        src="T3", dst="RACK-A", status="open",
    )
    rates = {(SKU, "RACK-A"): 1.5}
    p = plan(trolleys, stock_by, rates, {fetch.id: fetch}, now=0.0, racks=RACKS)
    assert all(not (t.kind == "fetch" and t.src == "T3") for t in p.actions)
    # still short: shortfall 45 - 4 - 8 in flight = 33 -> move 8 + reorder 25
    kinds = [(t.kind, t.qty) for t in p.actions]
    assert ("move", 8) in kinds
    assert ("reorder", 25) in kinds


def test_check_task_for_stalled_trolley():
    trolleys = {
        "T3": trolley("T3", contents={SKU: 8}, x=12.0, y=20.0),
        "T2": trolley(
            "T2", contents={SKU: 6}, x=52.0, y=32.0, moved_ts=-31.0
        ),
    }
    stock_by = {(SKU, "RACK-A"): 40}  # no run-out
    p = plan(trolleys, stock_by, {}, {}, now=0.0, racks=RACKS)
    checks = [t for t in p.actions if t.kind == "check"]
    assert len(checks) == 1
    assert checks[0].src == "T2"
    assert checks[0].dst == "T2"  # the runner walks to the trolley
    assert any("T2" in r and "RM" in r for r in p.reasons)


def test_no_second_check_while_one_open():
    trolleys = {
        "T2": trolley("T2", contents={SKU: 6}, x=52.0, y=32.0, moved_ts=-31.0)
    }
    stock_by = {(SKU, "RACK-A"): 40}
    check = Task(id="check:T2:T2->T2", ts=0.0, kind="check", sku="", qty=0,
                 src="T2", dst="T2", status="accepted")
    p = plan(trolleys, stock_by, {}, {check.id: check}, now=0.0, racks=RACKS)
    assert [t.kind for t in p.actions] == []


def test_rebalance_empty_trolley_to_near_rack_a(monkeypatch):
    # no idle empty trolley within 30 cm of Rack A -> pull the nearest one in
    monkeypatch.setattr(config, "EMPTY_TROLLEY_NEAR_CM", 30.0)
    trolleys = {
        "T1": trolley("T1", status="idle", contents={SKU: 3}, x=30.0, y=60.0),
        "T2": trolley("T2", contents={}, x=60.0, y=40.0),  # 32 cm: too far
        "T3": trolley("T3", contents={SKU: 2}, x=50.0, y=20.0),  # idle but loaded
    }
    stock_by = {(SKU, "RACK-A"): 40}
    p = plan(trolleys, stock_by, {}, {}, now=0.0, racks=RACKS)
    rebalances = [t for t in p.actions if t.kind == "rebalance"]
    assert len(rebalances) == 1
    assert rebalances[0].src == "T2"
    assert rebalances[0].dst == "RACK-A"


def test_no_rebalance_when_an_idle_empty_trolley_is_already_near_rack_a():
    trolleys = {
        "T1": trolley("T1", status="idle", contents={SKU: 3}, x=50.0, y=20.0),
        "T2": trolley("T2", contents={}, x=40.0, y=20.0),  # 8.9 cm from Rack A
    }
    stock_by = {(SKU, "RACK-A"): 40}
    p = plan(trolleys, stock_by, {}, {}, now=0.0, racks=RACKS)
    assert [t.kind for t in p.actions] == []


def test_rebalance_skips_a_trolley_already_sent_there():
    trolleys = {
        "T2": trolley("T2", contents={}, x=60.0, y=40.0),
    }
    stock_by = {(SKU, "RACK-A"): 40}
    rebalance = Task(
        id="rebalance:T2:T2->RACK-A", ts=0.0, kind="rebalance", sku="", qty=0,
        src="T2", dst="RACK-A", status="open",
    )
    p = plan(trolleys, stock_by, {}, {rebalance.id: rebalance}, now=0.0, racks=RACKS)
    assert [t.kind for t in p.actions] == []


def test_explain_template_mentions_the_source():
    from backend.app import explain

    trolleys, stock_by, rates = base_world()
    p = plan(trolleys, stock_by, rates, {}, now=0.0, racks=RACKS)
    text = explain.explain(p)
    assert isinstance(text, str)
    assert "T3" in text
    assert "risk" in text.lower()
