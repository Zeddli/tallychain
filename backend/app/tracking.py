"""Trolley position / status / contents derivation.

Trolley ids "T1"-"T3" map from markers 10-12 (config.TROLLEY_MARKERS).

Status rules:
- position change > 2 cm since the last sample -> moving, moved_ts = obs.ts
- no move for IDLE_AFTER_S -> idle
- not observed for LAST_SEEN_AMBER_S -> last_seen (keeps last x, y, zone)
"""

from dataclasses import replace

from backend.app import config
from backend.app.models import CartonState, Observation, TrolleyState
from backend.app.zones import zone_of

MOVE_THRESHOLD_CM = 2.0


def trolley_id_of(marker_id: int) -> str | None:
    return config.TROLLEY_MARKERS.get(marker_id)


def update_trolley(prev: TrolleyState | None, obs: Observation) -> TrolleyState:
    tid = config.TROLLEY_MARKERS[obs.marker_id]
    if prev is None:
        return TrolleyState(
            id=tid,
            x=obs.x,
            y=obs.y,
            zone=zone_of(obs.x, obs.y),
            status="moving",
            last_seen_ts=obs.ts,
            contents={},
            task_id=None,
            moved_ts=obs.ts,
        )
    moved = abs(obs.x - prev.x) > MOVE_THRESHOLD_CM or abs(obs.y - prev.y) > MOVE_THRESHOLD_CM
    moved_ts = obs.ts if moved else prev.moved_ts
    if moved:
        status = "moving"
    elif obs.ts - moved_ts >= config.IDLE_AFTER_S:
        status = "idle"
    elif prev.status == "last_seen":
        # seen again but not moved: restore the pre-occlusion status
        status = "idle" if obs.ts - moved_ts >= config.IDLE_AFTER_S else "moving"
    else:
        status = prev.status
    return replace(
        prev,
        x=obs.x,
        y=obs.y,
        zone=zone_of(obs.x, obs.y),
        status=status,
        last_seen_ts=obs.ts,
        moved_ts=moved_ts,
    )


def tick_trolley(t: TrolleyState, now: float, moved_ts: float) -> TrolleyState:
    """Periodic 1 Hz tick: age statuses between observations."""
    if now - t.last_seen_ts >= config.LAST_SEEN_AMBER_S:
        status = "last_seen"  # keeps last x, y, zone
    elif now - moved_ts >= config.IDLE_AFTER_S:
        status = "idle"
    elif t.status == "last_seen":
        status = "moving"
    else:
        status = t.status
    return replace(t, status=status)


def contents(trolley: TrolleyState, cartons: dict[int, CartonState]) -> dict[str, int]:
    """SKU -> count of non-missing cartons currently located on this trolley."""
    counts: dict[str, int] = {}
    for c in cartons.values():
        if c.location == trolley.id and not c.missing:
            counts[c.sku] = counts.get(c.sku, 0) + 1
    return counts
