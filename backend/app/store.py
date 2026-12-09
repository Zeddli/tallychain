"""SQLite event log + in-memory state; single source of truth.

Observations go into the `event` table (one transaction per POST via
executemany); trolley, rack, carton, alert and task state is derived in
memory. Rack positions are the mean board position of the rack's shelf
markers as seen by the overhead camera, falling back to config defaults.
"""

import json
import sqlite3
import threading
import time
from dataclasses import asdict, replace

from backend.app import config, tracking, cartons
from backend.app.models import Alert, CartonState, Observation, PickWave, RackState, StrategyPlan, Task, TrolleyState


def default_racks() -> dict[str, RackState]:
    return {
        rack_id: RackState(id=rack_id, x=x, y=y, levels=config.RACK_LEVELS)
        for rack_id, (x, y) in config.RACK_DEFAULTS.items()
    }


class Store:
    def __init__(self, db_path: str = "tallychain.db"):
        self.db_path = db_path
        self.conn = sqlite3.connect(db_path, check_same_thread=False)
        self.conn.execute(
            "CREATE TABLE IF NOT EXISTS event(ts REAL, type TEXT, payload TEXT)"
        )
        self.conn.commit()
        self.racks: dict[str, RackState] = default_racks()
        # floor plan size in cm (overhead frame / px_per_cm), from POST /floor
        self.floor: dict[str, float] = {"w": config.BOARD_W_CM, "h": config.BOARD_H_CM}
        self.trolleys: dict[str, TrolleyState] = {}
        self.cartons: dict[int, CartonState] = {}
        self.alerts: list[Alert] = []
        self.tasks: dict[str, Task] = {}
        self.waves: list[PickWave] = []
        self.events: list[dict] = []
        # last observation ts per source ("cctv", "rackcam", "picker"): lets
        # the tick loop tell a live camera from a silent one
        self.last_obs_ts: dict[str, float] = {}
        self.current_plan: StrategyPlan | None = None
        self.plan_signature: tuple | None = None
        # last load-cell count per location (Task 11): floors visible_counts
        self.scale_counts: dict[str, int] = {}
        # stable-id alerts currently true (runout / delay), updated in place
        self.active_runout: dict[str, Alert] = {}
        self.active_delays: dict[str, Alert] = {}
        self.task_seq = 0
        self._lock = threading.Lock()

    def add_observations(self, obs: list[Observation]) -> None:
        with self._lock:
            records = [
                (
                    o.ts,
                    "observation",
                    json.dumps(
                        {
                            "marker_id": o.marker_id,
                            "x": o.x,
                            "y": o.y,
                            "conf": o.conf,
                            "source": o.source,
                            "rack": o.rack,
                            "level": o.level,
                        }
                    ),
                )
                for o in obs
            ]
            # all observations of one POST in one transaction
            self.conn.executemany(
                "INSERT INTO event(ts, type, payload) VALUES (?, ?, ?)", records
            )
            self.conn.commit()

            ordered = sorted(obs, key=lambda o: o.ts)
            for o in ordered:
                if o.ts > self.last_obs_ts.get(o.source, float("-inf")):
                    self.last_obs_ts[o.source] = o.ts
            trolley_obs = [o for o in ordered if o.marker_id in config.TROLLEY_MARKERS]
            shelf_obs = [
                o
                for o in ordered
                if o.marker_id in config.SHELF_MARKERS and o.source == "cctv"
            ]
            carton_obs = [
                o
                for o in ordered
                if config.CARTON_ID_LO <= o.marker_id <= config.CARTON_ID_HI
            ]
            for o in trolley_obs:
                tid = config.TROLLEY_MARKERS[o.marker_id]
                self.trolleys[tid] = tracking.update_trolley(self.trolleys.get(tid), o)
            if shelf_obs:
                self._update_rack_positions(shelf_obs)
            if carton_obs:
                self.cartons, moves = cartons.update(
                    self.cartons, carton_obs, self.trolleys, self.racks
                )
                for ev in moves:
                    self.events.append(ev)
                    self.conn.execute(
                        "INSERT INTO event(ts, type, payload) VALUES (?, ?, ?)",
                        (ev["ts"], ev["type"], json.dumps(ev)),
                    )
                self.conn.commit()
            self._refresh_trolley_contents()

    def _update_rack_positions(self, shelf_obs: list[Observation]) -> None:
        """Rack position = mean board position of its shelf markers this batch."""
        by_rack: dict[str, list[tuple[float, float]]] = {}
        for o in shelf_obs:
            rack = config.SHELF_MARKERS[o.marker_id][0]
            by_rack.setdefault(rack, []).append((o.x, o.y))
        for rack, points in by_rack.items():
            state = self.racks.get(rack)
            if state is None:
                continue
            x = sum(p[0] for p in points) / len(points)
            y = sum(p[1] for p in points) / len(points)
            self.racks[rack] = replace(state, x=x, y=y)

    def set_floor(self, w: float, h: float) -> bool:
        """Floor plan size in cm from the overhead camera; True when changed."""
        changed = abs(self.floor["w"] - w) > 0.5 or abs(self.floor["h"] - h) > 0.5
        if changed:
            self.floor = {"w": float(w), "h": float(h)}
        return changed

    def log_event(self, type_: str, payload: dict) -> None:
        """Append a non-observation event (handover, scale, ...) to the log."""
        with self._lock:
            self.events.append({"type": type_, **payload})
            self.conn.execute(
                "INSERT INTO event(ts, type, payload) VALUES (?, ?, ?)",
                (payload.get("ts", 0.0), type_, json.dumps(payload)),
            )
            self.conn.commit()

    def apply_scale(self, location: str, sku: str, grams: float) -> int:
        """Turn a load-cell reading into a carton-count floor for `location`
        (Task 11). grams // CARTON_GRAMS[sku]; unknown SKUs are ignored."""
        per = config.CARTON_GRAMS.get(sku)
        if per:
            self.scale_counts[location] = max(0, int(grams // per))
        return self.scale_counts.get(location, 0)

    def _refresh_trolley_contents(self) -> None:
        for t in self.trolleys.values():
            t.contents = tracking.contents(t, self.cartons)

    def stock_by_rack(self) -> dict[tuple[str, str], int]:
        """(sku, rack id) -> count of non-missing cartons on that rack."""
        counts: dict[tuple[str, str], int] = {}
        for c in self.cartons.values():
            if c.missing or c.location not in config.RACK_IDS:
                continue
            key = (c.sku, c.location)
            counts[key] = counts.get(key, 0) + 1
        return counts

    def racks_payload(self) -> list[dict]:
        return [asdict(r) for r in self.racks.values()]

    def new_task_id(self, base: str) -> str:
        self.task_seq += 1
        return f"{base}#{self.task_seq}"

    def create_task(self, action: Task) -> Task:
        """Instantiate a plan action as a real open task with a unique id."""
        task = replace(action, id=self.new_task_id(action.id), ts=time.time())
        self.tasks[task.id] = task
        return task

    def close(self) -> None:
        self.conn.close()
