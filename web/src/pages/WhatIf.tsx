/* /whatif — floor simulator, linked from the dashboard header.
   LEFT: the active floor as it is right now (live racks and trolleys from
   /state, the current numbers) with its metrics from the headless
   simulator. RIGHT: a parameter panel (trolleys, racks, cameras, demand,
   reserve floor, shift) and the floor redrawn from those parameters —
   extra racks follow the active layout's pattern (side-by-side row or
   front/back aisles), extra trolleys park in the lanes, cameras show as
   icons with coverage circles. "Run simulation" replays the shift twice
   (POST /whatif: once as-is, once with the parameters) and shows Before
   vs After with green/red deltas plus the explanation. The floor plan
   drawings use the shared FloorPlan SVG renderer. */

import { useEffect, useMemo, useState } from "react";
import { ChevronLeft, Play } from "lucide-react";
import { apiGet, apiPost } from "../api";
import FloorPlan, { type PlanCamera, type PlanTrolley } from "../map/FloorPlan";
import type { FloorSize, LayoutInfo, Rack, Trolley } from "../types";

interface Metrics {
  stockouts: number;
  avg_wait_s: number;
  trolley_utilisation_pct: number;
  replenishment_trips: number;
  missed_detections: number;
  detection_coverage: number;
}

interface WhatIfResponse {
  before_params: Record<string, number>;
  after_params: Record<string, number>;
  before: Metrics;
  after: Metrics;
  deltas: Record<string, number>;
  explain: string;
  source: string;
}

interface FormState {
  trolleys: number;
  racks: number;
  cameras: number;
  demand_per_hour: number;
  reserve_floor: number;
  shift_minutes: number;
}

/* Which direction is an improvement, per metric. */
const LOWER_BETTER = new Set([
  "stockouts",
  "avg_wait_s",
  "trolley_utilisation_pct",
  "missed_detections",
]);

const METRIC_LABELS: Record<string, string> = {
  stockouts: "Stockouts",
  avg_wait_s: "Avg pick wait (s)",
  trolley_utilisation_pct: "Trolley utilisation (%)",
  replenishment_trips: "Replenishment trips",
  missed_detections: "Missed detections",
  detection_coverage: "Detection coverage",
};

const FIELDS: { key: keyof FormState; label: string; min: number; max: number }[] = [
  { key: "trolleys", label: "Trolleys (1-6)", min: 1, max: 6 },
  { key: "racks", label: "Racks (1-4)", min: 1, max: 4 },
  { key: "cameras", label: "Cameras (1-4)", min: 1, max: 4 },
  { key: "demand_per_hour", label: "Demand per hour", min: 0, max: 120 },
  { key: "reserve_floor", label: "Reserve floor", min: 0, max: 20 },
  { key: "shift_minutes", label: "Shift (min)", min: 15, max: 240 },
];

type Pattern = "side" | "aisle";

/* Extra racks follow the active layout's pattern: a side-by-side row
   against the back edge ("side"), or a back and a front row with an aisle
   between them ("aisle"). Trolleys park in the open lane; cameras hang
   off the front edge with coverage circles over the floor. */
function proposeLayout(
  pattern: Pattern,
  floor: FloorSize,
  nRacks: number,
  nTrolleys: number,
  nCameras: number
): { racks: Rack[]; trolleys: PlanTrolley[]; cameras: PlanCamera[] } {
  const RACK_W = 14;
  const RACK_D = 7;
  const M = 2;
  const name = (i: number) => `RACK-${String.fromCharCode(65 + (i % 26))}`;
  const racks: Rack[] = [];
  if (pattern === "side") {
    const total = nRacks * RACK_W;
    let x = floor.w / 2 - total / 2 + RACK_W / 2;
    for (let i = 0; i < nRacks; i++) {
      racks.push({ id: name(i), x, y: RACK_D / 2 + M, levels: 4, w: RACK_W, h: RACK_D });
      x += RACK_W;
    }
  } else {
    const back = Math.ceil(nRacks / 2);
    const front = nRacks - back;
    for (let i = 0; i < back; i++) {
      const x =
        back === 1 ? floor.w * 0.3 : floor.w * (0.15 + (0.7 * i) / (back - 1));
      racks.push({ id: name(i), x, y: RACK_D / 2 + M, levels: 4, w: RACK_W, h: RACK_D });
    }
    for (let i = 0; i < front; i++) {
      const x =
        front === 1 ? floor.w * 0.7 : floor.w * (0.3 + (0.4 * i) / (front - 1));
      racks.push({
        id: name(back + i),
        x,
        y: floor.h - RACK_D / 2 - M,
        levels: 4,
        w: RACK_W,
        h: RACK_D,
      });
    }
  }
  const laneY = pattern === "side" ? RACK_D + 8 : floor.h / 2;
  const trolleys: PlanTrolley[] = Array.from({ length: nTrolleys }, (_, i) => ({
    id: `T${i + 1}`,
    x: floor.w * ((i + 1) / (nTrolleys + 1)),
    y: laneY,
  }));
  const cameras: PlanCamera[] = Array.from({ length: nCameras }, (_, i) => ({
    x: floor.w * ((i + 1) / (nCameras + 1)),
    y: floor.h + 6,
    radius: Math.hypot(floor.w, floor.h) / 2 + 6,
  }));
  return { racks, trolleys, cameras };
}

function deltaClass(key: string, delta: number): string {
  if (delta === 0) return "";
  const better = LOWER_BETTER.has(key) ? delta < 0 : delta > 0;
  return better ? "whatif-delta-better" : "whatif-delta-worse";
}

function deltaText(delta: number): string {
  const sign = delta > 0 ? "+" : "";
  return `${sign}${delta}`;
}

export default function WhatIf() {
  const [form, setForm] = useState<FormState>({
    trolleys: 1,
    racks: 2,
    cameras: 1,
    demand_per_hour: 30,
    reserve_floor: 2,
    shift_minutes: 60,
  });
  const [pattern, setPattern] = useState<Pattern>("side");
  const [currentFloor, setCurrentFloor] = useState<FloorSize>({ w: 60, h: 45 });
  const [currentRacks, setCurrentRacks] = useState<Rack[]>([]);
  const [currentTrolleys, setCurrentTrolleys] = useState<PlanTrolley[]>([]);
  const [currentParams, setCurrentParams] = useState<Record<string, number> | null>(null);
  const [currentMetrics, setCurrentMetrics] = useState<Metrics | null>(null);
  const [result, setResult] = useState<WhatIfResponse | null>(null);
  const [running, setRunning] = useState(false);
  const [error, setError] = useState<string | null>(null);

  // the active floor: live racks and trolley positions from /state, plus
  // the current numbers and metrics (the backend derives "before" from the
  // live store, so a plain POST /whatif with no parameters is the baseline)
  useEffect(() => {
    apiGet<{ floor: FloorSize; layout?: LayoutInfo; racks: Rack[]; trolleys: Trolley[] }>("/state")
      .then((s) => {
        setCurrentFloor(s.floor);
        setPattern(s.layout?.name === "aisle" ? "aisle" : "side");
        setCurrentRacks(s.racks);
        setCurrentTrolleys(s.trolleys.map((t) => ({ id: t.id, x: t.x, y: t.y })));
      })
      .catch(() => {});
    apiPost<WhatIfResponse>("/whatif", {})
      .then((r) => {
        setCurrentParams(r.before_params);
        setCurrentMetrics(r.before);
      })
      .catch(() => {});
  }, []);

  function setField(key: keyof FormState, value: number) {
    setForm((f) => ({ ...f, [key]: value }));
  }

  function run() {
    setRunning(true);
    setError(null);
    apiPost<WhatIfResponse>("/whatif", form)
      .then(setResult)
      .catch(() => setError("Could not reach the warehouse laptop. Try again."))
      .finally(() => setRunning(false));
  }

  const proposed = useMemo(
    () => proposeLayout(pattern, currentFloor, form.racks, form.trolleys, form.cameras),
    [pattern, currentFloor, form.racks, form.trolleys, form.cameras]
  );

  return (
    <div className="whatif-body">
      <button type="button" className="btn btn-text picker-back" onClick={() => window.history.back()}>
        <ChevronLeft size={20} /> Back to Live
      </button>
      <h1 className="t-title">What-if simulator</h1>
      <p className="t-body" style={{ color: "var(--ink-muted)" }}>
        Try a different setup without touching the floor. The run replays the
        shift twice: once as-is, once with your numbers.
      </p>

      <div className="sim-layout">
        {/* LEFT: the active floor with the current numbers and metrics */}
        <section className="card sim-col" aria-label="Current floor">
          <h2 className="t-title sim-col-title">Current floor</h2>
          <div className="sim-chips">
            <span className="sim-chip">{currentParams?.trolleys ?? currentTrolleys.length} trolleys</span>
            <span className="sim-chip">{currentParams?.racks ?? currentRacks.length} racks</span>
            <span className="sim-chip">{currentParams?.cameras ?? 1} camera{(currentParams?.cameras ?? 1) === 1 ? "" : "s"}</span>
            <span className="sim-chip">{currentParams?.demand_per_hour ?? 30}/h demand</span>
          </div>
          <FloorPlan
            floor={currentFloor}
            racks={currentRacks}
            trolleys={currentTrolleys}
            cameras={[{ x: currentFloor.w / 2, y: currentFloor.h + 6, radius: Math.hypot(currentFloor.w, currentFloor.h) / 2 + 6 }]}
          />
          {currentMetrics !== null && (
            <table className="whatif-table">
              <thead>
                <tr>
                  <th>Metric</th>
                  <th>Now</th>
                </tr>
              </thead>
              <tbody>
                {(Object.keys(METRIC_LABELS) as string[]).map((key) => (
                  <tr key={key}>
                    <td>{METRIC_LABELS[key]}</td>
                    <td>{currentMetrics[key as keyof Metrics]}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </section>

        {/* RIGHT: parameters + the redrawn floor */}
        <section className="card sim-col" aria-label="Proposed floor">
          <h2 className="t-title sim-col-title">Proposed floor</h2>
          <div className="whatif-params">
            {FIELDS.map((f) => (
              <div className="whatif-param" key={f.key}>
                <label htmlFor={`whatif-${f.key}`}>{f.label}</label>
                <input
                  id={`whatif-${f.key}`}
                  type="number"
                  min={f.min}
                  max={f.max}
                  value={form[f.key]}
                  onChange={(e) => setField(f.key, Number(e.target.value))}
                />
              </div>
            ))}
          </div>
          <FloorPlan
            floor={currentFloor}
            racks={proposed.racks}
            trolleys={proposed.trolleys}
            cameras={proposed.cameras}
          />
          <button type="button" className="btn btn-primary sim-run" disabled={running} onClick={run}>
            <Play size={16} /> {running ? "Simulating + AI analysis…" : "Run simulation"}
          </button>
        </section>
      </div>

      {error !== null && (
        <div className="t-body" style={{ color: "var(--danger)" }}>
          {error}
        </div>
      )}

      {result !== null && (
        <>
          <div className="card">
            <table className="whatif-table">
              <thead>
                <tr>
                  <th>Metric</th>
                  <th>Before</th>
                  <th>After</th>
                  <th>Delta</th>
                </tr>
              </thead>
              <tbody>
                {(Object.keys(METRIC_LABELS) as string[])
                  .filter((key) => key in result.before)
                  .map((key) => (
                    <tr key={key}>
                      <td>{METRIC_LABELS[key]}</td>
                      <td>{result.before[key as keyof Metrics]}</td>
                      <td>{result.after[key as keyof Metrics]}</td>
                      <td className={deltaClass(key, result.deltas[key])}>
                        {deltaText(result.deltas[key])}
                      </td>
                    </tr>
                  ))}
              </tbody>
            </table>
          </div>
          <div className="card card-accent">
            <span className="t-body">{result.explain}</span>
            {result.source === "hunyuan" && (
              <div className="ai-rec-caption">Powered by Tencent Hunyuan</div>
          )}
          {result.source === "codebuddy" && (
            <div className="ai-rec-caption">AI by Tencent CodeBuddy</div>
            )}
          </div>
        </>
      )}
    </div>
  );
}
