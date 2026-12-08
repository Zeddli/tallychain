"""Task 6b: rebalance/replenish strategy tests (written before implementation).

Strategy rules in priority order (Review Focus 7 = in-flight stock counts):
1. FORWARD (sku, location) with minutes_left < RUNOUT_ALERT_MIN:
   shortfall = ceil(rate x COVER_MIN) - stock, minus in-flight qty of open or
   accepted fetch/move/reorder tasks for the same sku with dst FORWARD; then
   skip any action matching an open or accepted task (kind, sku, src, dst).
2. Stalled trolley -> check task to its zone.
3. Rebalance empty trolleys toward TARGET_EMPTY_TROLLEYS.
"""

import math

from backend.app.strategy import plan, score
from backend.app.models import Task, TrolleyState

SKU = "MILO-24"


def trolley(tid, zone, status="idle", contents=None, x=60.0, y=30.0, moved_ts=0.0):
    return TrolleyState(
        id=tid,
        x=x,
        y=y,
        zone=zone,
        status=status,
        last_seen_ts=0.0,
        contents=contents or {},
        task_id=None,
        moved_ts=moved_ts,
    )


def base_world():
    """FORWARD MILO stock 4, rate 1.0/min, idle T3 holding 8 MILO, reserve 10."""
    trolleys = {"T3": trolley("T3", "RESERVE", contents={SKU: 8}, x=12.0, y=20.0)}
    stock_by = {(SKU, "FORWARD"): 4, (SKU, "RESERVE"): 10}
    rates = {(SKU, "FORWARD"): 1.0}
    return trolleys, stock_by, rates


def test_plan_fetch_move_reorder_in_order():
    trolleys, stock_by, rates = base_world()
    p = plan(trolleys, stock_by, rates, {}, now=0.0)
    kinds = [(t.kind, t.src, t.qty) for t in p.actions]
    # shortfall = 30 - 4 = 26; 8 fetched, then reserve 10 - floor 2 = 8, then 10 to reorder
    assert kinds == [
        ("fetch", "T3", 8),
        ("move", "RESERVE", 8),
        ("reorder", "SUPPLIER", 10),
    ]
    assert p.actions[0].dst == "FORWARD"
    assert len(p.reasons) == len(p.actions)
    assert any("T3" in r for r in p.reasons)


def test_score_improves_after_plan():
    trolleys, stock_by, rates = base_world()
    p = plan(trolleys, stock_by, rates, {}, now=0.0)
    assert p.score_before["stockout_risk_min"] > p.score_after["stockout_risk_min"]
    assert p.score_after["stockout_risk_min"] < 26.0  # 4 stock -> 26 min unmet before


def test_score_keys_present():
    s = score({(SKU, "FORWARD"): 4}, {(SKU, "FORWARD"): 1.0}, {})
    assert set(s.keys()) == {"stockout_risk_min", "rm_at_risk", "idle_loaded_trolleys"}


def test_no_second_plan_while_tasks_open():
    trolleys, stock_by, rates = base_world()
    first = plan(trolleys, stock_by, rates, {}, now=0.0)
    open_tasks = {t.id: t for t in first.actions}
    second = plan(trolleys, stock_by, rates, open_tasks, now=1.0)
    assert [t.kind for t in second.actions if t.kind in ("fetch", "move", "reorder")] == []


def test_no_second_fetch_from_same_trolley_when_rate_rises():
    trolleys, stock_by, _ = base_world()
    fetch = Task(
        id="fetch:MILO-24:T3->FORWARD", ts=0.0, kind="fetch", sku=SKU, qty=8,
        src="T3", dst="FORWARD", status="open",
    )
    rates = {(SKU, "FORWARD"): 1.5}
    p = plan(trolleys, stock_by, rates, {fetch.id: fetch}, now=0.0)
    assert all(not (t.kind == "fetch" and t.src == "T3") for t in p.actions)
    # still short: shortfall 45 - 4 - 8 in flight = 33 -> move 8 + reorder 25
    kinds = [(t.kind, t.qty) for t in p.actions]
    assert ("move", 8) in kinds
    assert ("reorder", 25) in kinds


def test_check_task_for_stalled_trolley():
    trolleys = {
        "T3": trolley("T3", "RESERVE", contents={SKU: 8}, x=12.0, y=20.0),
        "T2": trolley(
            "T2", "AISLE", contents={SKU: 6}, x=52.0, y=32.0, moved_ts=-31.0
        ),
    }
    stock_by = {(SKU, "FORWARD"): 40}  # no run-out
    p = plan(trolleys, stock_by, {}, {}, now=0.0)
    checks = [t for t in p.actions if t.kind == "check"]
    assert len(checks) == 1
    assert checks[0].src == "T2"
    assert checks[0].dst == "AISLE"
    assert any("T2" in r and "RM" in r for r in p.reasons)


def test_no_second_check_while_one_open():
    trolleys = {
        "T2": trolley("T2", "AISLE", contents={SKU: 6}, x=52.0, y=32.0, moved_ts=-31.0)
    }
    stock_by = {(SKU, "FORWARD"): 40}
    check = Task(id="check:T2:T2->AISLE", ts=0.0, kind="check", sku="", qty=0,
                 src="T2", dst="AISLE", status="accepted")
    p = plan(trolleys, stock_by, {}, {check.id: check}, now=0.0)
    assert [t.kind for t in p.actions] == []


def test_rebalance_empty_trolley_to_forward():
    trolleys = {
        "T1": trolley("T1", "FORWARD", contents={SKU: 3}, x=30.0, y=20.0),
        "T2": trolley("T2", "AISLE", contents={}, x=52.0, y=32.0),
    }
    stock_by = {(SKU, "FORWARD"): 40}
    p = plan(trolleys, stock_by, {}, {}, now=0.0)
    rebalances = [t for t in p.actions if t.kind == "rebalance"]
    assert len(rebalances) == 1
    assert rebalances[0].src == "T2"
    assert rebalances[0].dst == "FORWARD"


def test_no_rebalance_when_target_already_met():
    trolleys = {
        "T1": trolley("T1", "FORWARD", status="idle", contents={}, x=30.0, y=20.0),
        "T2": trolley("T2", "AISLE", contents={}, x=52.0, y=32.0),
    }
    stock_by = {(SKU, "FORWARD"): 40}
    p = plan(trolleys, stock_by, {}, {}, now=0.0)
    assert [t.kind for t in p.actions] == []


def test_explain_template_mentions_the_source():
    from backend.app import explain

    trolleys, stock_by, rates = base_world()
    p = plan(trolleys, stock_by, rates, {}, now=0.0)
    text = explain.explain(p)
    assert isinstance(text, str)
    assert "T3" in text
    assert "risk" in text.lower()
