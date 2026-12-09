/* TypeScript mirrors of the backend dataclasses in backend/app/models.py.
   Field names match the Python models and the JSON of GET /state exactly. */

export type TrolleyStatus = "moving" | "idle" | "last_seen";

export interface Trolley {
  id: string;
  x: number;
  y: number;
  status: TrolleyStatus;
  last_seen_ts: number;
  contents: Record<string, number>;
  task_id: string | null;
  moved_ts: number;
  reversing?: boolean;
}

export interface Rack {
  id: string;
  x: number;
  y: number;
  levels: number;
  w: number;
  h: number;
}

/* Floor plan size in cm = overhead frame px / px_per_cm (backend /state "floor"). */
export interface FloorSize {
  w: number;
  h: number;
}

export interface Carton {
  marker_id: number;
  sku: string;
  location: string; // a trolley id, a rack id, or "FLOOR"
  x: number;
  y: number;
  last_seen_ts: number;
  missing: boolean;
  level: number | null;
  count_at_seen: number;
  pending_loc: string | null;
  pending_since: number | null;
  cctv_trolley_ts: number;
}

export type AlertKind = "missing" | "runout" | "check" | "delay" | "shortage";

export interface Alert {
  id: string;
  ts: number;
  kind: AlertKind;
  text: string;
  rm_at_risk: number;
  location: string;
}

export type TaskKind = "fetch" | "move" | "reorder" | "check" | "rebalance";
export type TaskStatus = "open" | "accepted" | "done" | "cancelled";

export interface Task {
  id: string;
  ts: number;
  kind: TaskKind;
  sku: string;
  qty: number;
  src: string;
  dst: string;
  status: TaskStatus;
  accepted_ts: number | null;
}

/* Active floor layout (backend layouts.LAYOUTS, switched by
   POST /floor/regenerate). */
export interface LayoutInfo {
  index: number;
  name: string;
}

export interface Snapshot {
  floor: FloorSize;
  layout?: LayoutInfo;
  racks: Rack[];
  trolleys: Trolley[];
  cartons: Carton[];
  alerts: Alert[];
  tasks: Task[];
}

/* StrategyPlan arrives as WS {"type": "strategy"} events (Task 6b). */
export interface StrategyPlan {
  ts: number;
  actions: Task[];
  reasons: string[];
  score_before: Record<string, number>;
  score_after: Record<string, number>;
  auto_applied?: boolean;
}

/* One row of GET /search (backend search.where). */
export interface SearchRow {
  location: string;
  qty: number;
  x: number;
  y: number;
  kind: "trolley" | "rack";
  status?: TrolleyStatus;
  level?: number | null;
}

/* {"type": "forecast"} payload: run-out minutes per (sku, RACK-A). */
export interface ForecastEntry {
  sku: string;
  location: string;
  rate_per_min: number;
  minutes_left: number;
}

export type WsMessage =
  | ({ type: "snapshot" } & Snapshot)
  | { type: "floor"; data: FloorSize }
  | { type: "rack"; data: Rack }
  | { type: "trolley"; data: Trolley }
  | { type: "carton"; data: Carton }
  | { type: "alert"; data: Alert }
  | { type: "alert_clear"; id: string }
  | { type: "forecast"; data: ForecastEntry[] }
  | { type: "task"; data: Task }
  | { type: "strategy"; data: StrategyPlan }
  /* {"type": "feed"} every tick: seconds since the cctv camera last posted
     (null = never). > LAST_SEEN_AMBER_S (10) means "Camera feed paused". */
  | { type: "feed"; data: FeedState };

export interface FeedState {
  cctv_age_s: number | null;
}
