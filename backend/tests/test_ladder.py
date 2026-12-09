"""Task 6: recommendation ladder (fetch -> move -> reorder) and SKU search.

Ladder: (1) idle trolleys holding the SKU, any position, largest first ->
fetch (a moving trolley is never raided); (2) RACK-B amount above
RESERVE_FLOOR -> move; (3) remainder -> reorder. Review Focus 5: never take
a donor below the floor.
"""

from backend.app.ladder import recommend
from backend.app.models import CartonState, RackState, TrolleyState
from backend.app.search import where

SKU = "MILO-24"


def trolley(tid, status="idle", contents=None, x=60.0, y=30.0):
    return TrolleyState(
        id=tid,
        x=x,
        y=y,
        status=status,
        last_seen_ts=0.0,
        contents=contents or {},
        task_id=None,
        moved_ts=0.0,
    )


def test_fetch_from_idle_trolley_holding_sku():
    trolleys = {"T3": trolley("T3", contents={SKU: 8})}
    tasks = recommend(SKU, 8, "RACK-A", trolleys, {"RACK-B": 0})
    assert len(tasks) == 1
    t = tasks[0]
    assert t.kind == "fetch"
    assert t.sku == SKU
    assert t.qty == 8
    assert t.src == "T3"
    assert t.dst == "RACK-A"


def test_fetch_then_move_covers_shortfall():
    trolleys = {"T3": trolley("T3", contents={SKU: 3})}
    tasks = recommend(SKU, 8, "RACK-A", trolleys, {"RACK-B": 10})
    assert [(t.kind, t.qty, t.src) for t in tasks] == [
        ("fetch", 3, "T3"),
        ("move", 5, "RACK-B"),
    ]


def test_floor_is_never_breached():
    # rack B holds 3, floor 2 -> move 1 + reorder 7 (Review Focus 5)
    tasks = recommend(SKU, 8, "RACK-A", {}, {"RACK-B": 3})
    assert [(t.kind, t.qty, t.src) for t in tasks] == [
        ("move", 1, "RACK-B"),
        ("reorder", 7, "SUPPLIER"),
    ]


def test_moving_trolley_stock_is_not_used():
    trolleys = {"T3": trolley("T3", status="moving", contents={SKU: 8})}
    tasks = recommend(SKU, 8, "RACK-A", trolleys, {"RACK-B": 0})
    assert [t.kind for t in tasks] == ["reorder"]


def test_idle_trolley_anywhere_can_be_raided():
    # a parked trolley far from the racks is still a donor
    trolleys = {"T2": trolley("T2", contents={SKU: 8}, x=110.0, y=60.0)}
    tasks = recommend(SKU, 8, "RACK-A", trolleys, {"RACK-B": 0})
    assert [(t.kind, t.src) for t in tasks] == [("fetch", "T2")]


def test_largest_trolley_first_and_stop_when_covered():
    trolleys = {
        "T2": trolley("T2", contents={SKU: 4}),
        "T3": trolley("T3", contents={SKU: 6}),
    }
    tasks = recommend(SKU, 9, "RACK-A", trolleys, {"RACK-B": 0})
    # T3 (6) first, then T2 covers the remaining 3
    assert [(t.kind, t.src, t.qty) for t in tasks] == [
        ("fetch", "T3", 6),
        ("fetch", "T2", 3),
    ]


def test_search_lists_idle_trolley_before_rack():
    trolleys = {
        "T3": trolley("T3", status="idle", contents={SKU: 8}, x=12.0, y=20.0),
        "T1": trolley("T1", status="moving", contents={SKU: 2}),
    }
    cartons = {
        100: CartonState(
            marker_id=100, sku=SKU, location="RACK-A", x=44.0, y=12.0,
            last_seen_ts=0.0, missing=False, level=2,
        ),
        101: CartonState(
            marker_id=101, sku=SKU, location="RACK-A", x=44.0, y=12.0,
            last_seen_ts=0.0, missing=False, level=2,
        ),
        102: CartonState(
            marker_id=102, sku=SKU, location="RACK-A", x=44.0, y=12.0,
            last_seen_ts=0.0, missing=False, level=1,
        ),
        103: CartonState(
            marker_id=103, sku=SKU, location="T3", x=13.0, y=21.0,
            last_seen_ts=0.0, missing=False,
        ),
    }
    rows = where(SKU, trolleys, cartons, RACKS)
    kinds = [r["kind"] for r in rows]
    assert kinds[0] == "trolley"  # trolleys first
    assert rows[0]["location"] == "T3"  # idle T3 before moving T1
    assert rows[0]["qty"] == 8  # trolley qty comes from its contents
    assert kinds.count("rack") == 2  # RACK-A levels 1 and 2
    rack_rows = [r for r in rows if r["kind"] == "rack"]
    l2 = next(r for r in rack_rows if r["level"] == 2)
    assert l2["qty"] == 2
    assert l2["location"] == "RACK-A"
    assert (l2["x"], l2["y"]) == (44.0, 12.0)  # rack position for the map highlight


RACKS = {
    "RACK-A": RackState(id="RACK-A", x=44.0, y=12.0, levels=3),
    "RACK-B": RackState(id="RACK-B", x=12.0, y=12.0, levels=3),
}
