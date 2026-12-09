"""Core dataclasses shared by vision, backend and simulator."""

from dataclasses import dataclass
from typing import Literal


@dataclass
class Observation:
    ts: float
    marker_id: int
    x: float
    y: float
    conf: float
    source: Literal["cctv", "rackcam", "picker"]
    # For rackcam: x/y are 0 and rack/level are set.
    rack: str | None = None
    level: int | None = None


@dataclass
class RackState:
    id: str
    x: float
    y: float
    levels: int
    # footprint in cm from /calibration/racks (x, y is the centre)
    w: float = 30.0
    h: float = 14.0


@dataclass
class TrolleyState:
    id: str
    x: float
    y: float
    status: Literal["moving", "idle", "last_seen"]
    last_seen_ts: float
    contents: dict[str, int]
    task_id: str | None
    # ts of the last position change (> 2 cm); drives the idle timer
    moved_ts: float = 0.0
    # True while the trolley drives backwards (the map keeps its heading)
    reversing: bool = False


@dataclass
class CartonState:
    marker_id: int
    sku: str
    # a trolley id, a rack id (with level), or "FLOOR" (x, y is then the
    # carton's own floor position)
    location: str
    x: float
    y: float
    last_seen_ts: float
    missing: bool
    # set only while the carton is on a rack
    level: int | None = None
    # how many cartons were visible at its location when it was last seen
    count_at_seen: int = 0
    # confirmation rules (no flapping between trolley, rack and floor)
    pending_loc: str | None = None
    pending_since: float | None = None
    # last ts a cctv observation placed this carton on a trolley
    cctv_trolley_ts: float = 0.0


@dataclass
class Alert:
    id: str
    ts: float
    kind: Literal["missing", "runout", "check", "delay", "shortage"]
    text: str
    rm_at_risk: float
    location: str


@dataclass
class Task:
    id: str
    ts: float
    kind: Literal["fetch", "move", "reorder", "check", "rebalance"]
    # for rebalance: sku is "", qty is 0, src is the trolley id
    sku: str
    qty: int
    src: str
    dst: str
    status: Literal["open", "accepted", "done", "cancelled"] = "open"
    accepted_ts: float | None = None


@dataclass
class PickWave:
    start_ts: float
    end_ts: float
    sku: str
    location: str


@dataclass
class StrategyPlan:
    ts: float
    actions: list[Task]
    reasons: list[str]
    score_before: dict[str, float]
    score_after: dict[str, float]
    # set when TALLY_AUTO_APPLY created the actions as tasks on broadcast
    auto_applied: bool = False
