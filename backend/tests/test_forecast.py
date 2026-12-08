"""Task 5: run-out forecast tests (written before implementation).

A pick (demand) = a move event whose src zone is FORWARD (the part before
"/", so "FORWARD/L2" counts) and whose dst is a trolley id. Moves from
RESERVE into FORWARD are replenishment, not demand. Review Focus 4: picks
inside a logged PickWave must be ignored by the forecast.
"""

from backend.app import forecast
from backend.app.models import PickWave

SKU = "MILO-24"
LOC = "FORWARD"


def move_event(src, dst, ts, sku=SKU):
    return {"type": "move", "marker_id": 100, "sku": sku, "src": src, "dst": dst, "ts": ts}


def test_rate_is_picks_per_minute_over_window():
    # 6 picks in the last 10 min -> 0.6/min
    picks = [100.0 + i * 60 for i in range(6)]  # t=100..105 min marks, now=700
    rate = forecast.rate_per_min(picks, 700.0, [], SKU, LOC)
    assert rate == 0.6


def test_old_picks_outside_window_do_not_count():
    picks = [0.0, 50.0, 690.0]
    rate = forecast.rate_per_min(picks, 700.0, [], SKU, LOC)
    assert rate == 1 / 10  # only the pick 10 s ago is inside the 600 s window


def test_picks_inside_a_wave_are_ignored():
    picks = [100.0 + i * 60 for i in range(6)]
    waves = [PickWave(start_ts=90.0, end_ts=500.0, sku=SKU, location=LOC)]
    rate = forecast.rate_per_min(picks, 700.0, waves, SKU, LOC)
    assert rate == 0.0


def test_wave_for_another_sku_or_location_still_counts():
    picks = [100.0 + i * 60 for i in range(6)]
    waves = [
        PickWave(start_ts=90.0, end_ts=500.0, sku="DETTOL-12", location=LOC),
        PickWave(start_ts=90.0, end_ts=500.0, sku=SKU, location="RESERVE"),
    ]
    rate = forecast.rate_per_min(picks, 700.0, waves, SKU, LOC)
    assert rate == 0.6


def test_minutes_left_none_when_rate_zero():
    assert forecast.minutes_left(6, [], 700.0, [], SKU, LOC) is None


def test_minutes_left_stock_divided_by_rate():
    picks = [100.0 + i * 60 for i in range(6)]
    assert forecast.minutes_left(6, picks, 700.0, [], SKU, LOC) == 10.0


def test_minutes_left_none_when_all_picks_in_wave():
    picks = [100.0 + i * 60 for i in range(6)]
    waves = [PickWave(start_ts=90.0, end_ts=500.0, sku=SKU, location=LOC)]
    assert forecast.minutes_left(6, picks, 700.0, waves, SKU, LOC) is None


def test_runout_alert_when_minutes_below_threshold():
    # stock 6, 6 picks in last 10 min -> 10.0 min left -> one alert (10 < 15)
    stock_by = {(SKU, LOC): 6}
    picks_by = {(SKU, LOC): [100.0 + i * 60 for i in range(6)]}
    alerts = forecast.runout_alerts(stock_by, picks_by, 700.0, [])
    assert len(alerts) == 1
    a = alerts[0]
    assert a.kind == "runout"
    assert "MILO-24" in a.text
    assert "FORWARD" in a.text
    assert a.location == LOC


def test_no_alert_when_minutes_above_threshold():
    # stock 30, same picks -> 50.0 min left, no alert
    stock_by = {(SKU, LOC): 30}
    picks_by = {(SKU, LOC): [100.0 + i * 60 for i in range(6)]}
    assert forecast.runout_alerts(stock_by, picks_by, 700.0, []) == []


def test_no_alert_when_all_picks_inside_a_wave():
    stock_by = {(SKU, LOC): 6}
    picks_by = {(SKU, LOC): [100.0 + i * 60 for i in range(6)]}
    waves = [PickWave(start_ts=90.0, end_ts=500.0, sku=SKU, location=LOC)]
    assert forecast.runout_alerts(stock_by, picks_by, 700.0, waves) == []


def test_no_alert_with_zero_picks():
    stock_by = {(SKU, LOC): 6}
    assert forecast.runout_alerts(stock_by, {}, 700.0, []) == []


def test_picks_by_location_extracts_forward_picks_from_move_events():
    events = [
        move_event("FORWARD/L2", "T1", 100.0),  # pick: FORWARD -> trolley
        move_event("FORWARD", "T2", 101.0),  # pick
        move_event("RESERVE", "FORWARD", 102.0),  # replenishment, not demand
        move_event("STAGING", "T1", 103.0),  # not from FORWARD
        move_event("FORWARD", "STAGING", 104.0),  # dst not a trolley
        move_event("FORWARD/L3", "T3", 105.0, sku="DETTOL-12"),
    ]
    picks = forecast.picks_by_location(events, now=700.0)
    assert set(picks.keys()) == {(SKU, "FORWARD"), ("DETTOL-12", "FORWARD")}
    assert picks[(SKU, "FORWARD")] == [100.0, 101.0]
    assert picks[("DETTOL-12", "FORWARD")] == [105.0]
