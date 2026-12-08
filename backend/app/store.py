"""SQLite event log + in-memory state; single source of truth.

Task 3 skeleton: observations go into the `event` table (one transaction per
POST via executemany) and trolley states are derived. Task 4 wires carton
movement into add_observations.
"""

import json
import sqlite3
import threading

from backend.app import config, tracking, cartons
from backend.app.models import Alert, CartonState, Observation, PickWave, Task, TrolleyState


class Store:
    def __init__(self, db_path: str = "tallychain.db"):
        self.db_path = db_path
        self.conn = sqlite3.connect(db_path, check_same_thread=False)
        self.conn.execute(
            "CREATE TABLE IF NOT EXISTS event(ts REAL, type TEXT, payload TEXT)"
        )
        self.conn.commit()
        self.trolleys: dict[str, TrolleyState] = {}
        self.cartons: dict[int, CartonState] = {}
        self.alerts: list[Alert] = []
        self.tasks: dict[str, Task] = {}
        self.waves: list[PickWave] = []
        self.events: list[dict] = []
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
            trolley_obs = [o for o in ordered if o.marker_id in config.TROLLEY_MARKERS]
            carton_obs = [
                o
                for o in ordered
                if config.CARTON_ID_LO <= o.marker_id <= config.CARTON_ID_HI
            ]
            for o in trolley_obs:
                tid = config.TROLLEY_MARKERS[o.marker_id]
                self.trolleys[tid] = tracking.update_trolley(self.trolleys.get(tid), o)
            if carton_obs:
                self.cartons, moves = cartons.update(self.cartons, carton_obs, self.trolleys)
                for ev in moves:
                    self.events.append(ev)
                    self.conn.execute(
                        "INSERT INTO event(ts, type, payload) VALUES (?, ?, ?)",
                        (ev["ts"], ev["type"], json.dumps(ev)),
                    )
                self.conn.commit()
            self._refresh_trolley_contents()

    def log_event(self, type_: str, payload: dict) -> None:
        """Append a non-observation event (handover, scale, ...) to the log."""
        with self._lock:
            self.events.append({"type": type_, **payload})
            self.conn.execute(
                "INSERT INTO event(ts, type, payload) VALUES (?, ?, ?)",
                (payload.get("ts", 0.0), type_, json.dumps(payload)),
            )
            self.conn.commit()

    def _refresh_trolley_contents(self) -> None:
        for t in self.trolleys.values():
            t.contents = tracking.contents(t, self.cartons)

    def close(self) -> None:
        self.conn.close()
