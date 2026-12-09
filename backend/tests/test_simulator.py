"""sim.simulator what-if timeline: determinism, sample cap, calibration.

The replay timeline (simulate_with_timeline) must keep the metrics dict
identical to simulate()'s, stay deterministic for a given seed, cap the
payload at MAX_TIMELINE_SAMPLES and place everything in the coordinates of
the placement it is given (the /whatif page's floor-plan layout). The
calibration tests pin the story the judges read: the baseline floor is busy
but not saturated, and every lever (trolleys, demand, reserve floor,
cameras) moves the metrics the sensible way."""

from sim.simulator import (
    MAX_TIMELINE_SAMPLES,
    PICK_FACE_PER_RACK,
    SIM_SKU,
    WhatIfParams,
    proposed_placement,
    simulate,
    simulate_with_timeline,
)

STATES = {"idle", "to_rack", "loaded", "returning"}
EVENT_KINDS = {"pick", "replenish", "stockout", "missed_detection"}


def test_timeline_deterministic_and_metrics_unchanged():
    p = WhatIfParams(trolleys=2, racks=2, demand_per_hour=45, shift_minutes=60)
    m1, tl1 = simulate_with_timeline(p)
    m2, tl2 = simulate_with_timeline(p)
    assert m1 == m2
    assert tl1 == tl2
    # simulate() keeps returning exactly the same metrics dict as before
    assert m1 == simulate(p)


def test_sample_cap_and_coverage():
    # a 60-minute shift is sampled every 30 s: 0..3600 -> 121 snapshots
    _m, tl = simulate_with_timeline(WhatIfParams(shift_minutes=60))
    assert len(tl["samples"]) == 121
    assert tl["samples"][0]["t_s"] == 0
    assert tl["samples"][-1]["t_s"] == 3600
    # a long shift stretches the interval instead of growing the payload
    _m, tl_long = simulate_with_timeline(WhatIfParams(shift_minutes=480))
    assert len(tl_long["samples"]) <= MAX_TIMELINE_SAMPLES


def test_baseline_is_plausible():
    """The default current floor (1 trolley, 2 racks, 30/h demand, 60 min)
    must read like a real shift: waits of tens of seconds to a few minutes,
    the trolley busy but not saturated, and the pick face refilled at least
    once when it drains toward the reserve floor."""
    m, _tl = simulate_with_timeline(
        WhatIfParams(trolleys=1, racks=2, cameras=1, demand_per_hour=30, shift_minutes=60)
    )
    assert 40 <= m["avg_wait_s"] <= 200
    assert 55 <= m["trolley_utilisation_pct"] < 85
    assert 1 <= m["replenishment_trips"] <= 3
    assert m["missed_detections"] >= 1  # 1 camera = 50% coverage


def test_more_trolleys_improve_the_shift():
    one, _ = simulate_with_timeline(WhatIfParams(trolleys=1, shift_minutes=30))
    six, _ = simulate_with_timeline(WhatIfParams(trolleys=6, shift_minutes=30))
    assert six["stockouts"] <= one["stockouts"]
    assert six["avg_wait_s"] < one["avg_wait_s"]
    assert six["trolley_utilisation_pct"] < one["trolley_utilisation_pct"]


def test_higher_demand_stresses_the_shift():
    base, _ = simulate_with_timeline(
        WhatIfParams(trolleys=2, demand_per_hour=30, shift_minutes=60)
    )
    busy, _ = simulate_with_timeline(
        WhatIfParams(trolleys=2, demand_per_hour=90, shift_minutes=60)
    )
    assert busy["avg_wait_s"] > base["avg_wait_s"]
    assert busy["trolley_utilisation_pct"] > base["trolley_utilisation_pct"]


def test_higher_reserve_floor_replenishes_earlier():
    """A higher reserve floor triggers replenishment sooner: no more
    stockouts than the low floor, and at least as many trips."""
    low, _ = simulate_with_timeline(
        WhatIfParams(trolleys=1, racks=1, demand_per_hour=120, reserve_floor=2, shift_minutes=60)
    )
    high, _ = simulate_with_timeline(
        WhatIfParams(trolleys=1, racks=1, demand_per_hour=120, reserve_floor=20, shift_minutes=60)
    )
    assert high["stockouts"] <= low["stockouts"]
    assert high["replenishment_trips"] >= low["replenishment_trips"]


def test_more_cameras_raise_coverage():
    one, _ = simulate_with_timeline(WhatIfParams(cameras=1, shift_minutes=30))
    four, _ = simulate_with_timeline(WhatIfParams(cameras=4, shift_minutes=30))
    assert four["detection_coverage"] > one["detection_coverage"]
    assert four["missed_detections"] < one["missed_detections"]


def test_timeline_shape_and_placement():
    placement = proposed_placement(120.0, 90.0, "side", 3, 2)
    _m, tl = simulate_with_timeline(
        WhatIfParams(racks=3, trolleys=2, demand_per_hour=60, shift_minutes=30),
        placement=placement,
    )
    assert [r["id"] for r in tl["racks"]] == ["RACK-A", "RACK-B", "RACK-C"]
    assert [t["id"] for t in tl["samples"][0]["trolleys"]] == ["T1", "T2"]
    fw = tl["floor"]["w"]
    assert fw == max(120.0, 3 * 46.0 + 4.0)  # the floor grows to fit the row
    rack_ids = {"RACK-A", "RACK-B", "RACK-C"}
    for sample in tl["samples"]:
        for tr in sample["trolleys"]:
            assert tr["state"] in STATES
            assert 0.0 <= tr["x"] <= fw and 0.0 <= tr["y"] <= 90.0
        for e in sample["events"]:
            assert e["kind"] in EVENT_KINDS
            assert e["rack"] in rack_ids
            assert e["sku"] == SIM_SKU
        assert set(sample["stock"]) == rack_ids
        for skus in sample["stock"].values():
            assert set(skus) == {SIM_SKU}
            for count in skus.values():
                assert count >= 0
    # the shift starts with every rack full
    start_stock = sum(
        v for skus in tl["samples"][0]["stock"].values() for v in skus.values()
    )
    assert start_stock == 3 * PICK_FACE_PER_RACK


def test_counters_match_metrics_at_the_end():
    p = WhatIfParams(trolleys=2, racks=2, demand_per_hour=45, shift_minutes=60)
    metrics, tl = simulate_with_timeline(p)
    final = tl["samples"][-1]["counters"]
    assert final["picks"] > 0
    assert final["stockouts"] == metrics["stockouts"]
    assert final["avg_wait_s"] == metrics["avg_wait_s"]


def test_stock_drains_and_replenishes():
    # high demand on a small pick face must drain below the initial stock
    # and log at least one replenishment
    _m, tl = simulate_with_timeline(
        WhatIfParams(trolleys=3, racks=1, demand_per_hour=90, shift_minutes=60)
    )
    totals = [
        sum(v for skus in s["stock"].values() for v in skus.values())
        for s in tl["samples"]
    ]
    assert min(totals) < PICK_FACE_PER_RACK
    kinds = {e["kind"] for s in tl["samples"] for e in s["events"]}
    assert "replenish" in kinds
    assert "pick" in kinds


def test_trolleys_stop_in_front_of_racks():
    """Trip stops sit just off the rack (lane side), so a trolley is never
    drawn on top of a rack while loaded."""
    placement = proposed_placement(120.0, 90.0, "side", 2, 1)
    _m, tl = simulate_with_timeline(
        WhatIfParams(trolleys=1, racks=2, demand_per_hour=60, shift_minutes=30),
        placement=placement,
    )
    rack_a = tl["racks"][0]
    for sample in tl["samples"]:
        for tr in sample["trolleys"]:
            if tr["state"] == "loaded":
                # below the back-row rack, clear of its footprint
                assert tr["y"] >= rack_a["y"] + rack_a["h"] / 2 + 2.0


def test_aisle_placement_front_row():
    placement = proposed_placement(120.0, 90.0, "aisle", 4, 3)
    assert [r["id"] for r in placement["racks"]] == ["RACK-A", "RACK-B", "RACK-C", "RACK-D"]
    ys = {r["y"] for r in placement["racks"]}
    assert len(ys) == 2  # a back row and a front row
    fw = placement["floor"]["w"]
    for r in placement["racks"]:  # every rack stays on the grown floor
        assert r["x"] - r["w"] / 2 >= 0.0
        assert r["x"] + r["w"] / 2 <= fw
    assert set(placement["trolley_homes"]) == {"T1", "T2", "T3"}
