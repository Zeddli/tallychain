/* TypeScript mirrors of the backend dataclasses in backend/app/models.py.
   Field names match the Python models and the JSON of GET /state exactly. */

export type TrolleyStatus = "moving" | "idle" | "last_seen";

export interface Trolley {
  id: string;
  x: number;
  y: number;
  zone: string | null;
  status: TrolleyStatus;
  last_seen_ts: number;
  contents: Record<string, number>;
  task_id: string | null;
  moved_ts: number;
}

export interface Carton {
  marker_id: number;
  sku: string;
  location: string; // a zone name or a trolley id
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

export type AlertKind = "missing" | "runout" | "check" | "delay";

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

export type Zones = Record<string, [number, number]>;

export interface Snapshot {
  trolleys: Trolley[];
  cartons: Carton[];
  alerts: Alert[];
  tasks: Task[];
  zones: Zones;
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
  kind: "trolley" | "zone";
  status?: TrolleyStatus;
  level?: number | null;
}

/* {"type": "forecast"} payload: run-out minutes per (sku, FORWARD). */
export interface ForecastEntry {
  sku: string;
  location: string;
  rate_per_min: number;
  minutes_left: number;
}

export type WsMessage =
  | ({ type: "snapshot" } & Snapshot)
  | { type: "trolley"; data: Trolley }
  | { type: "carton"; data: Carton }
  | { type: "alert"; data: Alert }
  | { type: "alert_clear"; id: string }
  | { type: "forecast"; data: ForecastEntry[] }
  | { type: "task"; data: Task }
  | { type: "strategy"; data: StrategyPlan };
