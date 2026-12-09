/* /whatif — what-if simulator (Task 9b), linked from the dashboard header.
   Sliders/number inputs for the parameters, a Run button, a Before/After
   comparison with the deltas coloured (green better, red worse) and the
   plain-language explanation. Runs POST /whatif, which executes the headless
   simulator twice (no sleeping) on the laptop. */

import { useState } from "react";
import { ChevronLeft, Play } from "lucide-react";
import { apiPost } from "../api";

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
};

const FIELDS: { key: keyof FormState; label: string; min: number; max: number }[] = [
  { key: "trolleys", label: "Trolleys (1-6)", min: 1, max: 6 },
  { key: "racks", label: "Racks (1-4)", min: 1, max: 4 },
  { key: "cameras", label: "Cameras (1-4)", min: 1, max: 4 },
  { key: "demand_per_hour", label: "Demand per hour", min: 0, max: 120 },
  { key: "reserve_floor", label: "Reserve floor", min: 0, max: 20 },
  { key: "shift_minutes", label: "Shift (min)", min: 15, max: 240 },
];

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
    trolleys: 3,
    racks: 2,
    cameras: 1,
    demand_per_hour: 30,
    reserve_floor: 2,
    shift_minutes: 60,
  });
  const [result, setResult] = useState<WhatIfResponse | null>(null);
  const [running, setRunning] = useState(false);
  const [error, setError] = useState<string | null>(null);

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

  return (
    <div className="whatif-body">
      <button type="button" className="btn btn-text picker-back" onClick={() => window.history.back()}>
        <ChevronLeft size={20} /> Back to Live
      </button>
      <h1 className="t-title">What-if simulator</h1>
      <p className="t-body" style={{ color: "var(--ink-muted)" }}>
        Try a different setup without touching the table. The run replays the
        shift twice: once as-is, once with your numbers.
      </p>

      <div className="card whatif-params">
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

      <button
        type="button"
        className="btn btn-primary"
        disabled={running}
        onClick={run}
      >
        <Play size={16} /> {running ? "Running…" : "Run"}
      </button>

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
                {(Object.keys(METRIC_LABELS) as string[]).map((key) => (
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
          </div>
        </>
      )}
    </div>
  );
}
