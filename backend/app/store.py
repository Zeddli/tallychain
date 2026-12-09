"""SQLite event log + in-memory state; single source of truth.

Observations go into the `event` table (one transaction per POST via
executemany); trolley, rack, carton, alert and task state is derived in
memory. Rack positions come from calibration (POST /calibration/racks via
the /setup page, persisted in calibration.json), falling back to config
defaults until calibrated.
"""

import json
import sqlite3
import threading
import time
from dataclasses import asdict, replace

from backend.app import calibration, cartons, config, layouts, tracking, cartons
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
        # SKUs seen stocked per rack (seeded or scanned in): shortage alerts
        # only cover rack/SKU combinations that are actually stocked
        self.stocked_skus: dict[str, set[str]] = {}
        # stable-id alerts currently true (runout / delay / shortage),
        # updated in place
        self.active_runout: dict[str, Alert] = {}
        self.active_delays: dict[str, Alert] = {}
        self.active_shortage: dict[str, Alert] = {}
        self.task_seq = 0
        # active floor layout index (layouts.LAYOUTS), switched by
        # POST /floor/regenerate
        self.layout_index: int = 0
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
            carton_obs = [
                o
                for o in ordered
                if config.CARTON_ID_LO <= o.marker_id <= config.CARTON_ID_HI
            ]
            for o in trolley_obs:
                tid = config.TROLLEY_MARKERS[o.marker_id]
                self.trolleys[tid] = tracking.update_trolley(self.trolleys.get(tid), o)
            if carton_obs and config.CARTON_MOVES_FROM_CAMERA:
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
            elif carton_obs:
                # Demo mode (CARTON_MOVES_FROM_CAMERA = False): cameras keep
                # last_seen fresh but never move a carton — location changes
                # come only from a phone scan (POST /scan).
                for o in carton_obs:
                    c = self.cartons.get(o.marker_id)
                    if c is not None:
                        c.last_seen_ts = o.ts
                        c.missing = False
            self._refresh_trolley_contents()

    def apply_calibration_racks(self, racks: list[dict], persist: bool = True) -> dict[str, RackState]:
        """Install racks calibrated in /setup ({"id","x","y","w","h"} cm).

        The first rack is the pick face. Persists to calibration.json unless
        persist=False (used at start-up, the file is already the source).
        """
        if persist:
            racks = calibration.save_racks(racks)
        self.racks = {
            r["id"]: RackState(
                id=r["id"], x=r["x"], y=r["y"], levels=config.RACK_LEVELS, w=r["w"], h=r["h"]
            )
            for r in racks
        }
        return self.racks

    def set_floor(self, w: float, h: float) -> bool:
        """Floor plan size in cm from the overhead camera; True when changed."""
        changed = abs(self.floor["w"] - w) > 0.5 or abs(self.floor["h"] - h) > 0.5
        if changed:
            self.floor = {"w": float(w), "h": float(h)}
        return changed

    def apply_layout(self, index: int) -> dict:
        """Switch to layouts.LAYOUTS[index]: rebuild the floor plan and the
        racks, park trolleys at the layout's home positions and re-seat
        rack cartons at the new rack centres. Returns
        {"index", "name", "floor", "racks"}."""
        lay = layouts.get(index)
        self.layout_index = index % len(layouts.LAYOUTS)
        self.floor = dict(lay["floor"])
        self.racks = {
            r["id"]: RackState(
                id=r["id"], x=r["x"], y=r["y"], levels=config.RACK_LEVELS, w=r["w"], h=r["h"]
            )
            for r in lay["racks"]
        }
        now = time.time()
        for tid, (x, y) in lay["trolley_home"].items():
            t = self.trolleys.get(tid)
            if t is None:
                # the trolley is on the floor plan from the start, parked
                self.trolleys[tid] = TrolleyState(
                    id=tid, x=x, y=y, status="idle", last_seen_ts=now,
                    contents={}, task_id=None, moved_ts=now,
                )
            else:
                t.x, t.y = x, y
                t.moved_ts = now
        rack_pos = {rid: (r.x, r.y) for rid, r in self.racks.items()}
        for c in self.cartons.values():
            if c.location in rack_pos:
                c.x, c.y = rack_pos[c.location]
        return {
            "index": self.layout_index,
            "name": lay["name"],
            "floor": dict(self.floor),
            "racks": self.racks_payload(),
        }

    def layout_payload(self) -> dict:
        lay = layouts.get(self.layout_index)
        return {"index": self.layout_index, "name": lay["name"]}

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

    def seed_inventory(self) -> None:
        """Opening stock for the live demo (silent; no-op when cartons exist).

        RACK-A (the pick face) is LOW on MILO-24: 1 carton against a reserve
        floor of 3. RACK-B holds the reserve: 4 x MILO-24 plus the other
        SKUs spread over the shelf levels."""
        if self.cartons:
            return
        now = time.time()
        items = [
            # (marker_id, sku, rack, level)
            (100, "MILO-24", config.RACK_A, 1),
            (140, "NESCAFE-12", config.RACK_A, 2),
            (141, "NESCAFE-12", config.RACK_A, 2),
            (160, "MAGGI-30", config.RACK_A, 3),
            (161, "MAGGI-30", config.RACK_A, 3),
            (190, "DUTCHLADY-6", config.RACK_A, 4),
            (191, "DUTCHLADY-6", config.RACK_A, 4),
            (118, "MILO-24", config.RACK_B, 1),
            (119, "MILO-24", config.RACK_B, 2),
            (120, "MILO-24", config.RACK_B, 3),
            (121, "MILO-24", config.RACK_B, 4),
            (130, "NESCAFE-12", config.RACK_B, 1),
            (131, "NESCAFE-12", config.RACK_B, 2),
            (132, "NESCAFE-12", config.RACK_B, 3),
            (162, "MAGGI-30", config.RACK_B, 1),
            (163, "MAGGI-30", config.RACK_B, 2),
            (164, "MAGGI-30", config.RACK_B, 3),
            (192, "DUTCHLADY-6", config.RACK_B, 1),
            (193, "DUTCHLADY-6", config.RACK_B, 2),
        ]
        for marker_id, sku, rack, level in items:
            r = self.racks.get(rack)
            if r is None:
                continue
            self.cartons[marker_id] = CartonState(
                marker_id=marker_id,
                sku=sku,
                location=rack,
                x=r.x,
                y=r.y,
                last_seen_ts=now,
                missing=False,
                level=level,
            )
            self.mark_stocked(rack, sku)
        self._refresh_trolley_contents()

    def mark_stocked(self, location: str, sku: str) -> None:
        """Record that `location` (a rack) stocks `sku` (scans and seeding)."""
        if location in self.racks:
            self.stocked_skus.setdefault(location, set()).add(sku)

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
