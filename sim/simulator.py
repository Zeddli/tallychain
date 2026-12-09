"""Scripted demo events when no camera is running (backup demo feed).

`python -m sim.simulator --scenario demo` posts the whole story to the API in
real time. The script is a list of (second, action, ...) steps; every second
each trolley, each carton riding a trolley and each parked carton is "seen"
by the simulated overhead camera, exactly like the vision worker would.

No board, no shelf markers: coordinates are floor cm (the overhead camera
frame scaled by marker size), and rack positions come from calibration
(POST /calibration/racks via /setup). Until racks are calibrated the store
falls back to config.RACK_DEFAULTS — Rack A (pick face) at (44, 12), Rack B
(reserve) at (12, 12) — which is what the demo relies on.

End state after SCENARIO_END_S (Day-2 verify):
- Rack A keeps 3 x MILO-24 after the pick spike, so the runout alert reads
  "MILO-24 runs out in 5 min at Rack A", not 0.
- T1 picks the 6 MILO from Rack A and rolls away with them (still moving at
  the end, so it is neither a donor nor stalled).
- T3 parks idle with 8 x MILO-24 (hidden stock); the ladder auto-applies
  `fetch` T3 -> RACK-A plus `move` RACK-B -> RACK-A (reserve above the
  floor), so no reorder is needed at all.
- exactly one `missing` alert: "1 x MILO-24 missing from T2 near Rack A".
- T2 stalls 35 s (2 cartons) -> one `delay` alert and a `check` task.

Positions are floor centimetres; every approach path keeps more than the
8 cm trolley radius away from parked cartons, so nothing is relocated by
accident and the only move events are the scripted loads.
"""

import argparse
import heapq
import random
import time
from dataclasses import asdict, dataclass

import httpx

from backend.app import config
from backend.app.models import Observation

# Cartons ride inside the 8 cm trolley radius; one deterministic offset slot
# per carton so two cartons on the same trolley never overlap.
RIDING_OFFSETS = [
    (1.0, 1.0),
    (-1.0, 1.0),
    (1.0, -1.0),
    (-1.0, -1.0),
    (2.5, 0.0),
    (-2.5, 0.0),
    (0.0, 2.5),
    (0.0, -2.5),
]

SCENARIO_END_S = 49

# The demo script: (second, action, ...) applied at the start of their second.
#   ("trolley", tid, x, y)       trolley position from this second on
#   ("load", tid, [carton_ids])  the runner lifts these cartons onto the trolley
#   ("stock", marker_id, x, y)   carton parked at a fixed spot (a rack)
#   ("vanish", marker_id)        carton stops being seen (hidden / taken)
SCENARIO: list[tuple] = [
    # -- t=0: opening state ------------------------------------------------
    (0.0, "trolley", "T1", 50.0, 22.0),  # T1 waits empty below Rack A
    (0.0, "trolley", "T2", 58.0, 30.0),  # T2 waits holding 1 MILO + 2 DETTOL
    (0.0, "trolley", "T3", 10.0, 60.0),  # T3 starts in the corner with 8 MILO
    (0.0, "load", "T2", [114, 134, 135]),  # 114 MILO-24, 134/135 DETTOL-12
    (0.0, "load", "T3", [106, 107, 108, 109, 110, 111, 112, 113]),  # 8 x MILO-24
    (0.0, "stock", 100, 41.0, 10.0),  # Rack A holds 9 x MILO-24 ...
    (0.0, "stock", 101, 43.0, 10.0),
    (0.0, "stock", 102, 45.0, 10.0),
    (0.0, "stock", 103, 47.0, 10.0),
    (0.0, "stock", 104, 41.0, 13.0),
    (0.0, "stock", 105, 43.0, 13.0),
    (0.0, "stock", 115, 45.0, 13.0),
    (0.0, "stock", 116, 47.0, 13.0),
    (0.0, "stock", 117, 44.0, 16.0),
    (0.0, "stock", 118, 10.0, 9.0),  # ... Rack B holds 9 x MILO-24 (reserve)
    (0.0, "stock", 119, 12.0, 9.0),
    (0.0, "stock", 120, 14.0, 9.0),
    (0.0, "stock", 121, 10.0, 13.0),
    (0.0, "stock", 122, 14.0, 13.0),
    (0.0, "stock", 123, 12.0, 16.0),
    (0.0, "stock", 124, 9.0, 12.0),
    (0.0, "stock", 125, 15.0, 12.0),
    (0.0, "stock", 126, 12.0, 7.0),
    (0.0, "stock", 130, 8.0, 10.0),  # plus DETTOL and MAGGI
    (0.0, "stock", 131, 16.0, 10.0),
    (0.0, "stock", 132, 8.0, 14.0),
    (0.0, "stock", 133, 16.0, 14.0),
    (0.0, "stock", 160, 10.0, 15.0),
    (0.0, "stock", 161, 14.0, 15.0),
    # -- t=2-6: T1 drives below the Rack A stack and waits there -----------
    (2.0, "trolley", "T1", 47.5, 24.0),
    (4.0, "trolley", "T1", 45.0, 26.0),
    (6.0, "trolley", "T1", 42.0, 26.0),  # parked 13 cm clear of the stack
    # -- t=12: T2 shifts, then the MILO vanishes from it. MISSING_AFTER_S
    #    = 15 s, so the missing alert fires on the tick at t=35 -----------
    (12.0, "trolley", "T2", 61.0, 32.0),
    (20.0, "vanish", 114),
    # -- t=14: T2 stops. Idle from t=34, stalled from t=44 (35 s by t=49) --
    (14.0, "trolley", "T2", 58.0, 35.0),
    # -- t=10-20: T3 drives in and parks idle with its 8 MILO --------------
    (10.0, "trolley", "T3", 14.0, 54.0),
    (12.0, "trolley", "T3", 19.0, 47.0),
    (14.0, "trolley", "T3", 22.0, 44.0),
    (16.0, "trolley", "T3", 25.0, 41.5),
    (18.0, "trolley", "T3", 28.0, 39.0),
    (20.0, "trolley", "T3", 31.0, 37.0),  # parks; idle from t=40
    # -- t=24-26: T1 drives below the Rack A stack and waits there ---------
    (24.0, "trolley", "T1", 47.0, 24.0),
    (26.0, "trolley", "T1", 44.0, 26.0),  # parked 10 cm clear of the stack
    # -- t=42: pick spike - T1 loads 6 of the 9 MILO (confirmed t=43).
    #    Rack A keeps 3, so the alert says "runs out in 5 min"; T3 is idle,
    #    so the ladder fetches from T3 and moves the reserve ---------------
    (42.0, "load", "T1", [100, 101, 102, 103, 104, 105]),
    # -- t=44-48: T1 rolls away with the picked cartons --------------------
    (44.0, "trolley", "T1", 52.0, 30.0),
    (46.0, "trolley", "T1", 64.0, 36.0),
    (48.0, "trolley", "T1", 76.0, 42.0),  # last move; never idle in-window
]

# steps are applied in list order; keep them strictly by time
SCENARIO.sort(key=lambda step: step[0])

_TROLLEY_MARKER = {name: marker for marker, name in config.TROLLEY_MARKERS.items()}


class DemoRun:
    """Replays SCENARIO one second at a time; `observe(t)` returns what the
    simulated overhead camera sees at second t (ts values are relative)."""

    def __init__(self) -> None:
        self._i = 0
        self.trolley_pos: dict[str, tuple[float, float]] = {}
        self.riding: dict[str, list[int]] = {}
        self.fixed: dict[int, tuple[float, float]] = {}
        self.vanished: set[int] = set()
        self._slot: dict[int, int] = {}

    def _apply(self, step: tuple) -> None:
        kind = step[1]
        if kind == "trolley":
            _, _t, tid, x, y = step
            self.trolley_pos[tid] = (x, y)
        elif kind == "load":
            _, _t, tid, carton_ids = step
            riding = self.riding.setdefault(tid, [])
            for cid in carton_ids:
                self.fixed.pop(cid, None)
                self._slot[cid] = len(riding) % len(RIDING_OFFSETS)
                riding.append(cid)
        elif kind == "stock":
            _, _t, cid, x, y = step
            self.fixed[cid] = (x, y)
        elif kind == "vanish":
            self.vanished.add(step[2])
        else:
            raise ValueError(f"unknown scenario action: {kind}")

    def observe(self, t: float) -> list[Observation]:
        while self._i < len(SCENARIO) and SCENARIO[self._i][0] <= t:
            self._apply(SCENARIO[self._i])
            self._i += 1
        obs: list[Observation] = []
        for tid, (x, y) in self.trolley_pos.items():
            obs.append(
                Observation(
                    ts=t, marker_id=_TROLLEY_MARKER[tid], x=x, y=y, conf=1.0, source="cctv"
                )
            )
        for tid, carton_ids in self.riding.items():
            x, y = self.trolley_pos[tid]
            for cid in carton_ids:
                if cid in self.vanished:
                    continue
                dx, dy = RIDING_OFFSETS[self._slot[cid]]
                obs.append(
                    Observation(ts=t, marker_id=cid, x=x + dx, y=y + dy, conf=1.0, source="cctv")
                )
        for cid, (x, y) in self.fixed.items():
            if cid in self.vanished:
                continue
            obs.append(Observation(ts=t, marker_id=cid, x=x, y=y, conf=1.0, source="cctv"))
        return obs


def run(api: str, scenario: str = "demo") -> None:
    """Post the scripted run to the live API in real time (1 s per step)."""
    if scenario != "demo":
        raise SystemExit(f"unknown scenario: {scenario}")
    run_obj = DemoRun()
    base = time.time()
    with httpx.Client(timeout=5.0) as client:
        for t in range(0, SCENARIO_END_S + 1):
            batch = run_obj.observe(float(t))
            for o in batch:
                o.ts = base + t
            r = client.post(f"{api}/observations", json=[asdict(o) for o in batch])
            r.raise_for_status()
            print(f"t={t:3d}s  posted {len(batch)} observations")
            if t < SCENARIO_END_S:
                time.sleep(1.0)
    print("demo done — GET /state now shows the Day-2 end state")


def main() -> None:
    parser = argparse.ArgumentParser(description="TallyChain demo simulator")
    parser.add_argument("--scenario", default="demo")
    parser.add_argument("--api", default="http://localhost:8000")
    args = parser.parse_args()
    run(args.api, args.scenario)


# ---- what-if simulation (Task 9b): headless, fast, no sleeping ----
#
# The same story the scripted demo tells, compressed into a discrete-event
# model: picks arrive (Poisson), each pick needs a free trolley for a round
# trip, the pick face drains and a replenishment trip refills it when it
# hits the reserve floor. Fewer cameras = lower detection coverage
# (min(1, cameras * 0.5)) so some picks/replenishments are "missed".
# Deterministic: a fixed seed, so the same parameters give the same metrics.

PICK_FACE_PER_RACK = 24  # cartons a rack holds on its pick face
REPLENISH_BATCH = 12  # cartons moved per replenishment trip
DEFAULT_DEMAND_PER_HOUR = 30
DEFAULT_SHIFT_MINUTES = 60
DEFAULT_CAMERAS = 1  # the table setup: one overhead phone
DETECTION_COVERAGE_PER_CAMERA = 0.5
WHATIF_SEED = 20261209


@dataclass
class WhatIfParams:
    trolleys: int = 3
    racks: int = 2
    cameras: int = DEFAULT_CAMERAS
    demand_per_hour: int = DEFAULT_DEMAND_PER_HOUR
    reserve_floor: int = 2
    shift_minutes: int = DEFAULT_SHIFT_MINUTES


def simulate(p: WhatIfParams, seed: int = WHATIF_SEED) -> dict:
    """Run the model headless; returns the metrics dict for POST /whatif."""
    rng = random.Random(seed)
    coverage = min(1.0, p.cameras * DETECTION_COVERAGE_PER_CAMERA)
    horizon = float(max(1, p.shift_minutes))
    rate = max(0.0, float(p.demand_per_hour)) / 60.0

    stock = max(1, p.racks) * PICK_FACE_PER_RACK
    free_at = [0.0] * max(1, p.trolleys)  # trolley i is busy until free_at[i]
    stockouts = 0
    wait_min = 0.0
    picks = 0
    busy_min = 0.0
    events_seen = 0
    missed = 0
    replenishments = 0

    # (time, seq, kind); seq keeps the heap stable for equal times
    events: list[tuple[float, int, str]] = []
    seq = 0
    t = rng.expovariate(rate) if rate > 0 else float("inf")
    while t <= horizon:
        heapq.heappush(events, (t, seq, "pick"))
        seq += 1
        t += rng.expovariate(rate) if rate > 0 else float("inf")
    replenish_in_flight = False

    def take_trolley(when: float, trip_min: float) -> float:
        """Reserve the first free trolley; returns (start, busy added)."""
        i = min(range(len(free_at)), key=lambda i: free_at[i])
        start = max(when, free_at[i])
        free_at[i] = start + trip_min
        return start

    while events:
        now, _, kind = heapq.heappop(events)
        if kind == "replenish-done":
            replenish_in_flight = False
            stock += REPLENISH_BATCH
            replenishments += 1
            continue
        # a pick
        picks += 1
        events_seen += 1
        if rng.random() > coverage:
            missed += 1
        if stock <= 0:
            stockouts += 1  # the picker finds the pick face empty
        start = take_trolley(now, config.SIM_MOVE_MIN)
        wait_min += start - now
        busy_min += config.SIM_MOVE_MIN
        if stock > 0:
            stock -= 1
        # the pick face hit the reserve floor: send one replenishment trip
        if stock <= max(0, p.reserve_floor) and not replenish_in_flight:
            replenish_in_flight = True
            take_trolley(now, config.SIM_FETCH_MIN)
            busy_min += config.SIM_FETCH_MIN
            heapq.heappush(events, (now + config.SIM_FETCH_MIN, seq, "replenish-done"))
            seq += 1

    # trips that start near the shift's end run past it; a trolley is never
    # more than fully utilised, so clamp
    utilisation = min(
        100.0, busy_min / (max(1, p.trolleys) * horizon) * 100.0
    )
    return {
        "stockouts": stockouts,
        "avg_wait_s": round((wait_min / picks) * 60.0, 1) if picks else 0.0,
        "trolley_utilisation_pct": round(utilisation, 1),
        "replenishment_trips": replenishments,
        "missed_detections": missed,
        "detection_coverage": round(coverage, 2),
    }


WHATIF_METRIC_KEYS = (
    "stockouts",
    "avg_wait_s",
    "trolley_utilisation_pct",
    "replenishment_trips",
    "missed_detections",
)


if __name__ == "__main__":
    main()
