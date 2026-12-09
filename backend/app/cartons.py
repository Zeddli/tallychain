"""Carton location, movement confirmation and missing detection.

Locations: a trolley id, a rack id ("RACK-A"/"RACK-B", with level when the
rack camera assigned it), or "FLOOR" (x, y is the carton's own position).

Location rules (per carton, observations applied in ts order):
1. Candidate: cctv -> locate(x, y, trolleys, racks): nearest trolley within
   CARTON_ON_TROLLEY_RADIUS_CM, else nearest rack within RACK_RADIUS_CM,
   else FLOOR (records cctv_trolley_ts when on a trolley); rackcam ->
   obs.rack, ignored entirely while a fresh cctv reading (< 3 s) has the
   carton on a trolley.
2. Confirmation: a location change needs the same candidate for >= 1.0 s;
   one move event per confirmed change.
3. Coordinates: cctv updates x/y; rackcam never does (first rackcam-only
   sighting gets its rack's position).
4. Level: rackcam sets it; a cctv move to a trolley, another rack or the
   floor clears it.
5. Move events carry src as "RACK-A/L2" when the carton had a level.
6. Every applied observation refreshes last_seen_ts and count_at_seen.
"""

import math

from backend.app import config
from backend.app.models import Alert, CartonState, Observation, RackState, TrolleyState

CONFIRM_S = 1.0
RACKCAM_IGNORE_S = 3.0
FLOOR = "FLOOR"


def locate(
    x: float,
    y: float,
    trolleys: dict[str, TrolleyState],
    racks: dict[str, RackState] | None = None,
) -> str | None:
    """Nearest trolley within CARTON_ON_TROLLEY_RADIUS_CM, else nearest rack
    within RACK_RADIUS_CM, else FLOOR."""
    best_id: str | None = None
    best_d = math.inf
    for tid, t in trolleys.items():
        d = math.hypot(x - t.x, y - t.y)
        if d <= config.CARTON_ON_TROLLEY_RADIUS_CM and d < best_d:
            best_id, best_d = tid, d
    if best_id is not None:
        return best_id
    for rid, r in (racks or {}).items():
        d = math.hypot(x - r.x, y - r.y)
        if d <= config.RACK_RADIUS_CM and d < best_d:
            best_id, best_d = rid, d
    if best_id is not None:
        return best_id
    return FLOOR


def _rack_centre(rack: str, racks: dict[str, RackState]) -> tuple[float, float]:
    r = racks.get(rack)
    if r is not None:
        return r.x, r.y
    default = config.RACK_DEFAULTS.get(rack)
    if default is not None:
        return default
    return config.BOARD_W_CM / 2.0, config.BOARD_H_CM / 2.0


def _is_trolley(location: str, trolleys: dict[str, TrolleyState]) -> bool:
    return location in trolleys


def _new_state(o: Observation, trolleys, racks) -> CartonState:
    if o.source == "rackcam":
        rack = o.rack or "UNKNOWN"
        x, y = _rack_centre(rack, racks)
        return CartonState(
            marker_id=o.marker_id,
            sku=config.sku_of(o.marker_id) or "UNKNOWN",
            location=rack,
            x=x,
            y=y,
            last_seen_ts=o.ts,
            missing=False,
            level=o.level,
        )
    candidate = locate(o.x, o.y, trolleys, racks)
    return CartonState(
        marker_id=o.marker_id,
        sku=config.sku_of(o.marker_id) or "UNKNOWN",
        location=candidate or FLOOR,
        x=o.x,
        y=o.y,
        last_seen_ts=o.ts,
        missing=False,
        level=None,
        cctv_trolley_ts=o.ts if _is_trolley(candidate or "", trolleys) else 0.0,
    )


def _apply(state: CartonState | None, o: Observation, trolleys, racks, states, events):
    if state is None:
        state = _new_state(o, trolleys, racks)
        states[state.marker_id] = state
        _refresh_seen(state, o, states)
        return state

    # Rule 1: a fresh overhead reading on a trolley beats the rack camera.
    if o.source == "rackcam":
        if _is_trolley(state.location, trolleys) and o.ts - state.cctv_trolley_ts < RACKCAM_IGNORE_S:
            return state  # ignore the rackcam observation entirely

    if o.source == "rackcam":
        candidate = o.rack or "UNKNOWN"
    else:
        candidate = locate(o.x, o.y, trolleys, racks) or FLOOR
        if _is_trolley(candidate, trolleys):
            state.cctv_trolley_ts = o.ts

    if candidate == state.location:
        # no location change; keep the level (rule 4), clear any pending move
        state.pending_loc = None
        state.pending_since = None
        if o.source == "rackcam":
            state.level = o.level
        else:
            state.x, state.y = o.x, o.y  # rule 3: cctv always updates x, y
    elif state.pending_loc == candidate:
        if state.pending_since is not None and o.ts - state.pending_since >= CONFIRM_S:
            _commit(state, candidate, o, events)
        # else: still pending for this same candidate, keep original pending_since
    else:
        state.pending_loc = candidate
        state.pending_since = o.ts
        if o.source != "rackcam":
            state.x, state.y = o.x, o.y  # rule 3

    _refresh_seen(state, o, states)
    return state


def _commit(state: CartonState, candidate: str, o: Observation, events) -> None:
    src_label = f"{state.location}/L{state.level}" if state.level is not None else state.location
    if o.source == "rackcam":
        state.location = candidate
        state.level = o.level  # rackcam never changes x, y (rule 3)
    else:
        state.location = candidate
        state.level = None  # moving to a trolley, another rack or the floor (rule 4)
        state.x, state.y = o.x, o.y
    state.pending_loc = None
    state.pending_since = None
    events.append(
        {
            "type": "move",
            "marker_id": state.marker_id,
            "sku": state.sku,
            "src": src_label,
            "dst": state.location,
            "ts": o.ts,
        }
    )


def _refresh_seen(state: CartonState, o: Observation, states) -> None:
    # Rule 6: on every applied observation refresh last_seen and the location count.
    state.last_seen_ts = o.ts
    state.missing = False  # seen again -> not missing
    state.count_at_seen = sum(
        1
        for c in states.values()
        if c.location == state.location and not c.missing
    )


def update(
    prev: dict[int, CartonState],
    obs: list[Observation],
    trolleys: dict[str, TrolleyState],
    racks: dict[str, RackState] | None = None,
) -> tuple[dict[int, CartonState], list[dict]]:
    """Apply a batch of observations; returns (states, move events).

    Observations are grouped per marker id (deduped) and applied in ts order.
    """
    states = dict(prev)
    events: list[dict] = []
    by_marker: dict[int, list[Observation]] = {}
    for o in sorted(obs, key=lambda o: o.ts):
        if config.CARTON_ID_LO <= o.marker_id <= config.CARTON_ID_HI:
            by_marker.setdefault(o.marker_id, []).append(o)
    for marker_id, o_list in by_marker.items():
        state = states.get(marker_id)
        for o in o_list:
            state = _apply(state, o, trolleys, racks or {}, states, events)
    return states, events


def _location_point(
    location: str,
    carton: CartonState,
    trolleys: dict[str, TrolleyState],
    racks: dict[str, RackState],
) -> tuple[float, float] | None:
    """Board position of a location, for "near Rack A" naming."""
    if location in trolleys:
        t = trolleys[location]
        return t.x, t.y
    if location in racks:
        r = racks[location]
        return r.x, r.y
    if location == FLOOR:
        return carton.x, carton.y
    return None


def _location_label(location: str, trolleys: dict[str, TrolleyState]) -> str:
    if location == FLOOR:
        return "the floor"
    if location in config.RACK_IDS:
        return config.rack_display(location)  # "Rack A"
    return location  # trolley id


def find_missing(
    states: dict[int, CartonState],
    now: float,
    visible_counts: dict[str, int],
    trolleys: dict[str, TrolleyState] | None = None,
    racks: dict[str, RackState] | None = None,
) -> list[Alert]:
    """Flag cartons unseen for MISSING_AFTER_S whose location count dropped.

    A hidden carton (under a stack) keeps the count the same and is never
    flagged. Marked cartons get missing=True so they are not re-alerted.
    Text: "1 × MILO-24 missing from T2 near Rack A"; the rack suffix appears
    when the location sits within NEAR_RACK_CM of exactly one rack.
    """
    alerts: list[Alert] = []
    trolleys = trolleys or {}
    racks = racks or {}
    for c in states.values():
        if c.missing:
            continue
        if now - c.last_seen_ts < config.MISSING_AFTER_S:
            continue
        if visible_counts.get(c.location, 0) >= c.count_at_seen:
            continue
        c.missing = True
        near: str | None = None
        point = _location_point(c.location, c, trolleys, racks)
        if point is not None:
            candidates = [
                r
                for r in racks.values()
                if math.hypot(point[0] - r.x, point[1] - r.y) <= config.NEAR_RACK_CM
            ]
            if candidates:
                candidates.sort(
                    key=lambda r: math.hypot(point[0] - r.x, point[1] - r.y)
                )
                near = config.rack_display(candidates[0].id)
        text = f"1 × {c.sku} missing from {_location_label(c.location, trolleys)}"
        if near:
            text += f" near {near}"
        alerts.append(
            Alert(
                id=f"missing-{c.marker_id}-{int(now)}",
                ts=now,
                kind="missing",
                text=text,
                rm_at_risk=config.rm_of(c.sku),
                location=c.location,
            )
        )
    return alerts
