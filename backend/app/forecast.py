"""Run-out forecast per (sku, rack).

A pick (demand) = a move event whose src rack is RACK-A (the part before
"/", so "RACK-A/L2" counts) and whose dst is a trolley id. Moves from RACK-B
into RACK-A are replenishment, not demand. Stock keys use the rack only
("RACK-A"), all shelf levels summed.

Formula: rate = picks in the last PICK_RATE_WINDOW_S (excluding those inside
a logged PickWave for that sku+rack) / window minutes;
minutes left = stock / rate.
"""

import math

from backend.app import config
from backend.app.models import Alert, PickWave

PICK_RACK = config.RACK_A


def picks_by_location(events: list[dict], now: float) -> dict[tuple[str, str], list[float]]:
    """Extract pick timestamps per (sku, rack) from move events.

    Only picks within PICK_RATE_WINDOW_S of `now` are kept.
    """
    picks: dict[tuple[str, str], list[float]] = {}
    for ev in events:
        if ev.get("type") != "move":
            continue
        src_rack = ev.get("src", "").split("/")[0]
        dst = ev.get("dst", "")
        if src_rack != PICK_RACK:
            continue
        if dst not in config.TROLLEY_MARKERS.values():
            continue
        ts = ev.get("ts", 0.0)
        if now - ts > config.PICK_RATE_WINDOW_S:
            continue
        key = (ev.get("sku", ""), src_rack)
        picks.setdefault(key, []).append(ts)
    return picks


def _is_in_wave(ts: float, waves: list[PickWave], sku: str, location: str) -> bool:
    return any(
        w.sku == sku and w.location == location and w.start_ts <= ts <= w.end_ts
        for w in waves
    )


def rate_per_min(
    picks: list[float], now: float, waves: list[PickWave], sku: str, location: str
) -> float:
    """Picks per minute over the last PICK_RATE_WINDOW_S, wave picks excluded."""
    recent = [t for t in picks if 0 <= now - t <= config.PICK_RATE_WINDOW_S]
    counted = [t for t in recent if not _is_in_wave(t, waves, sku, location)]
    return len(counted) / (config.PICK_RATE_WINDOW_S / 60.0)


def minutes_left(
    stock: int,
    picks: list[float],
    now: float,
    waves: list[PickWave],
    sku: str,
    location: str,
) -> float | None:
    rate = rate_per_min(picks, now, waves, sku, location)
    if rate == 0.0:
        return None
    return stock / rate


def runout_alerts(
    stock_by: dict[tuple[str, str], int],
    picks_by: dict[tuple[str, str], list[float]],
    now: float,
    waves: list[PickWave],
) -> list[Alert]:
    """One runout alert per (sku, RACK-A) that runs out inside
    RUNOUT_ALERT_MIN. rm_at_risk = the unmet demand inside COVER_MIN,
    valued in RM."""
    alerts: list[Alert] = []
    keys = set(stock_by) | set(picks_by)
    for sku, loc in sorted(keys):
        stock = stock_by.get((sku, loc), 0)
        picks = picks_by.get((sku, loc), [])
        rate = rate_per_min(picks, now, waves, sku, loc)
        if rate == 0.0:
            continue
        minutes = stock / rate
        if minutes >= config.RUNOUT_ALERT_MIN:
            continue
        shortfall = max(0, math.ceil(rate * config.COVER_MIN) - stock)
        alerts.append(
            Alert(
                id=f"runout-{sku}-{loc}",
                ts=now,
                kind="runout",
                text=f"{sku} runs out in {minutes:.0f} min at {config.rack_display(loc)}",
                rm_at_risk=shortfall * config.rm_of(sku),
                location=loc,
            )
        )
    return alerts
