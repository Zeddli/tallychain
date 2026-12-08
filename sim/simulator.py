"""Scripted demo events when no camera is running (backup demo feed).

`python -m sim.simulator --scenario demo` posts the whole story to the API in
real time. The script is a list of (second, action, ...) steps; every second
each trolley, each carton riding a trolley and each parked carton is "seen"
by the simulated overhead camera, exactly like the vision worker would.

End state after SCENARIO_END_S (Task 7 Step 5, Day-2 verify):
- T3 idle in RESERVE holding 8 x MILO-24 (returned overflow: hidden stock,
  not a stalled transfer). It parks before the pick spike so the strategy
  can fetch from it — an auto-applied reorder would otherwise cover the
  shortfall in-flight and suppress the fetch task (Review Focus 7).
- T1 picks the 6 MILO from FORWARD and parks in STAGING with them; the pick
  spike raises a `runout` alert for MILO-24 at FORWARD and the strategy
  auto-applies a `fetch` task T3 -> FORWARD.
- exactly one `missing` alert for a carton from T2,
- T2 stalls in the AISLE (stalled transfer) -> one `delay` alert and a
  `check` task.

Positions are board centimetres; every approach path keeps more than the
8 cm trolley radius away from parked cartons, so nothing is relocated by
accident and the only move events are the scripted loads.
"""

import argparse
import time
from dataclasses import asdict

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

SCENARIO_END_S = 50

# The demo script: (second, action, ...) applied at the start of their second.
#   ("trolley", tid, x, y)       trolley position from this second on
#   ("load", tid, [carton_ids])  the runner lifts these cartons onto the trolley
#   ("stock", marker_id, x, y)   carton parked at a fixed spot (FORWARD rack)
#   ("vanish", marker_id)        carton stops being seen (hidden / taken)
SCENARIO: list[tuple] = [
    # -- t=0: opening state ------------------------------------------------
    (0.0, "trolley", "T1", 44.0, 68.0),  # T1 waits empty in FORWARD, south side
    (0.0, "trolley", "T2", 40.0, 30.0),  # T2 waits in FORWARD holding 1 MILO + 1 DETTOL
    (0.0, "trolley", "T3", 12.0, 20.0),  # T3 already parked idle in RESERVE with 8 MILO
    (0.0, "load", "T2", [110, 131]),  # 110 MILO-24 and 131 DETTOL-12 ride on T2
    (0.0, "load", "T3", [106, 107, 108, 109, 111, 112, 113, 114]),  # 8 x MILO-24 on T3
    (0.0, "stock", 100, 26.0, 6.0),  # FORWARD rack holds 6 x MILO-24 ...
    (0.0, "stock", 101, 26.0, 10.0),
    (0.0, "stock", 102, 26.0, 14.0),
    (0.0, "stock", 103, 26.0, 18.0),
    (0.0, "stock", 104, 26.0, 22.0),
    (0.0, "stock", 105, 26.0, 26.0),
    (0.0, "stock", 132, 44.0, 6.0),  # ... and 4 x DETTOL-12 on the other side
    (0.0, "stock", 133, 44.0, 10.0),
    (0.0, "stock", 134, 44.0, 14.0),
    (0.0, "stock", 135, 44.0, 18.0),
    # -- t=2-4: T1 drives to the MILO stack and waits there ----------------
    (2.0, "trolley", "T1", 36.0, 52.0),
    (3.0, "trolley", "T1", 32.0, 42.0),
    (4.0, "trolley", "T1", 32.0, 36.0),  # T1 parks beside the MILO stack (idle from t=24)
    # -- t=16: pick spike part 1 - T2 loads the 4 DETTOL (confirmed t=17) --
    (16.0, "trolley", "T2", 40.0, 22.0),  # T2 backs up to the DETTOL stack
    (16.0, "load", "T2", [132, 133, 134, 135]),
    # -- t=18-19: T2 rolls into the AISLE and stops ------------------------
    (18.0, "trolley", "T2", 46.0, 28.0),
    (19.0, "trolley", "T2", 52.0, 32.0),  # T2 stalls here (6 cartons, then 5)
    # -- t=25: one MILO vanishes from T2. MISSING_AFTER_S = 15 s, so the
    #    missing alert fires on the tick at t=39 --------------------------
    (25.0, "vanish", 110),
    # -- t=28: pick spike part 2 - T1 loads all 6 MILO (confirmed t=29;
    #    T3 has been idle since t=20, so the strategy fetches from it) ----
    (28.0, "load", "T1", [100, 101, 102, 103, 104, 105]),
    # -- t=29-32: T1 carries the 6 MILO to STAGING -------------------------
    (29.0, "trolley", "T1", 46.0, 42.0),
    (30.0, "trolley", "T1", 64.0, 44.0),
    (31.0, "trolley", "T1", 82.0, 46.0),
    (32.0, "trolley", "T1", 90.0, 46.0),  # T1 parks in STAGING with the picked cartons
]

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
    print("demo done — GET /state now shows the Task 7 Step 5 end state")


def main() -> None:
    parser = argparse.ArgumentParser(description="TallyChain demo simulator")
    parser.add_argument("--scenario", default="demo")
    parser.add_argument("--api", default="http://localhost:8000")
    args = parser.parse_args()
    run(args.api, args.scenario)


if __name__ == "__main__":
    main()
