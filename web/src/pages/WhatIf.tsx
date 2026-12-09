/* /whatif — floor simulator, linked from the dashboard header.
   LEFT: the active floor as it is right now (live racks and trolleys from
   /state, the current numbers) with its metrics from the headless
   simulator. RIGHT: a parameter panel (trolleys, racks, cameras, demand,
   reserve floor, shift) and the floor redrawn from those parameters —
   extra racks follow the active layout's pattern (side-by-side row or
   front/back aisles), extra trolleys park in the lanes, cameras show as
   icons with coverage circles. "Run simulation" replays the shift twice
   (POST /whatif: once as-is, once with the parameters) and plays both
   replays back side by side: trolleys drive their trips, stock bars drain
   on picks and refill on replenishments, stockouts and missed detections
   pulse on the racks, with a shared playback bar (play/pause, scrubber,
   speed) and two Before-vs-After charts. The Before/After metric table and
   the explanation appear when the replay reaches the end of the shift
   (or straight away for users who prefer reduced motion). */

import { useEffect, useMemo, useRef, useState } from "react";
import { ChevronLeft, Pause, Play } from "lucide-react";
import { apiGet, apiPost } from "../api";
import FloorPlan, {
  type PlanCamera,
  type PlanPulse,
  type PlanTrolley,
  type PlanTrolleyState,
} from "../map/FloorPlan";
import type { FloorSize, LayoutInfo, Rack, Trolley } from "../types";

interface Metrics {
  stockouts: number;
  avg_wait_s: number;
  trolley_utilisation_pct: number;
  replenishment_trips: number;
  missed_detections: number;
  detection_coverage: number;
}

interface SampleEvent {
  kind: "pick" | "replenish" | "stockout" | "missed_detection";
  rack: string;
  sku: string;
}

interface SampleCounters {
  picks: number;
  stockouts: number;
  avg_wait_s: number;
  busy_pct: number;
}

interface TimelineSample {
  t_s: number;
  trolleys: { id: string; x: number; y: number; state: PlanTrolleyState }[];
  stock: Record<string, Record<string, number>>;
  events: SampleEvent[];
  counters: SampleCounters;
}

interface Timeline {
  shift_minutes: number;
  sample_every_s: number;
  sku: string;
  floor?: FloorSize;
  reserve_floor?: number;
  racks: Rack[];
  samples: TimelineSample[];
}

interface WhatIfResponse {
  before_params: Record<string, number>;
  after_params: Record<string, number>;
  before: Metrics;
  after: Metrics;
  deltas: Record<string, number>;
  explain?: string;
  source?: string;
  timeline_before?: Timeline;
  timeline_after?: Timeline;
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

/* Playback speeds: 1x plays a shift in about a minute, 10x in ~6 s. */
const SPEEDS = [1, 4, 10];
const SPEED_SIM_S_PER_REAL_S = 60;

type Pattern = "side" | "aisle";

/* Extra racks follow the active layout's pattern: a side-by-side row
   against the back edge ("side"), or a back and a front row with an aisle
   between them ("aisle"). Racks are the same size as the live floor's, so
   both cards draw at the same scale; when the row does not fit, the floor
   grows wider (the card zooms out) instead of squashing the racks.
   Trolleys park in the open lane; cameras hang off the front edge with
   coverage circles over the floor. */
function proposeLayout(
  pattern: Pattern,
  floor: FloorSize,
  liveRacks: Rack[],
  nRacks: number,
  nTrolleys: number,
  nCameras: number
): { racks: Rack[]; trolleys: PlanTrolley[]; cameras: PlanCamera[]; floor: FloorSize } {
  const RACK_W = liveRacks[0]?.w ?? 46;
  const RACK_D = liveRacks[0]?.h ?? 16;
  const W = Math.max(floor.w, nRacks * RACK_W + 4);
  const backY = RACK_D / 2 + 4;
  const frontY = floor.h - backY;
  const name = (i: number) => `RACK-${String.fromCharCode(65 + (i % 26))}`;
  const racks: Rack[] = [];
  if (pattern === "side") {
    const total = nRacks * RACK_W;
    let x = W / 2 - total / 2 + RACK_W / 2;
    for (let i = 0; i < nRacks; i++) {
      racks.push({ id: name(i), x, y: backY, levels: 4, w: RACK_W, h: RACK_D });
      x += RACK_W;
    }
  } else {
    const back = Math.ceil(nRacks / 2);
    const front = nRacks - back;
    for (let i = 0; i < back; i++) {
      const x =
        back === 1 ? W * 0.3 : W * (0.25 + (0.5 * i) / (back - 1));
      racks.push({ id: name(i), x, y: backY, levels: 4, w: RACK_W, h: RACK_D });
    }
    for (let i = 0; i < front; i++) {
      const x =
        front === 1 ? W * 0.7 : W * (0.3 + (0.4 * i) / (front - 1));
      racks.push({
        id: name(back + i),
        x,
        y: frontY,
        levels: 4,
        w: RACK_W,
        h: RACK_D,
      });
    }
  }
  const laneY = pattern === "side" ? backY + 30 : floor.h / 2;
  const trolleys: PlanTrolley[] = Array.from({ length: nTrolleys }, (_, i) => ({
    id: `T${i + 1}`,
    x: W * ((i + 1) / (nTrolleys + 1)),
    y: laneY,
  }));
  const cameras: PlanCamera[] = Array.from({ length: nCameras }, (_, i) => ({
    x: W * ((i + 1) / (nCameras + 1)),
    y: floor.h + 6,
    radius: Math.hypot(W, floor.h) / 2 + 6,
  }));
  return { racks, trolleys, cameras, floor: { w: W, h: floor.h } };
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

/* Detection coverage is a 0..1 fraction; show it as a percentage. */
function metricText(key: string, value: number): string {
  if (key === "detection_coverage") return `${Math.round(value * 100)}%`;
  return String(value);
}

/* Delta between the two runs, computed here for every metric the response
   carries (the backend only sends deltas for its core metric keys). */
function deltaFor(key: string, before: Metrics, after: Metrics): number {
  return Number((after[key as keyof Metrics] - before[key as keyof Metrics]).toFixed(1));
}

function deltaFormat(key: string, delta: number): string {
  if (key === "detection_coverage") {
    return `${delta > 0 ? "+" : ""}${Math.round(delta * 100)}%`;
  }
  return deltaText(delta);
}

function fmtClock(totalS: number): string {
  const s = Math.max(0, Math.round(totalS));
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
}

/* One replay frame at playback time t (seconds into the shift): trolleys
   interpolated between the two surrounding samples, stock bars eased the
   same way, the window's most recent visible event as a pulse and the
   cumulative counters. */
interface Frame {
  trolleys: PlanTrolley[];
  stock: Record<string, number>;
  pulse: PlanPulse | null;
  counters: SampleCounters;
}

const ZERO_COUNTERS: SampleCounters = { picks: 0, stockouts: 0, avg_wait_s: 0, busy_pct: 0 };

function frameAt(tl: Timeline, t: number): Frame {
  const s = tl.samples;
  if (s.length === 0) {
    return { trolleys: [], stock: {}, pulse: null, counters: ZERO_COUNTERS };
  }
  let k = 0;
  while (k + 1 < s.length && s[k + 1].t_s <= t) k++;
  const a = s[k];
  const b = s[Math.min(k + 1, s.length - 1)];
  const span = Math.max(1e-6, b.t_s - a.t_s);
  const f = Math.max(0, Math.min(1, (t - a.t_s) / span));
  const bMap = new Map(b.trolleys.map((tr) => [tr.id, tr]));
  const trolleys: PlanTrolley[] = a.trolleys.map((tr) => {
    const nb = bMap.get(tr.id);
    const x = nb ? tr.x + (nb.x - tr.x) * f : tr.x;
    const y = nb ? tr.y + (nb.y - tr.y) * f : tr.y;
    const state: PlanTrolleyState = f >= 0.5 && nb ? nb.state : tr.state;
    return { id: tr.id, x, y, state };
  });
  const stock: Record<string, number> = {};
  for (const [rid, skus] of Object.entries(a.stock)) {
    const av = Object.values(skus)[0] ?? 0;
    const bv = Object.values(b.stock[rid] ?? {})[0] ?? av;
    stock[rid] = av + (bv - av) * f;
  }
  const evSample = f < 0.6 ? a : b;
  const visible = evSample.events.filter(
    (e): e is SampleEvent & { kind: "stockout" | "missed_detection" } =>
      e.kind === "stockout" || e.kind === "missed_detection"
  );
  const last = visible[visible.length - 1];
  const pulse: PlanPulse | null = last
    ? { rack: last.rack, kind: last.kind, key: `${evSample.t_s}:${visible.length - 1}` }
    : null;
  return { trolleys, stock, pulse, counters: a.counters };
}

function CounterStrip({ counters }: { counters: SampleCounters }) {
  return (
    <div className="sim-counters" aria-label="Shift counters">
      <span className="sim-chip">Picks {counters.picks}</span>
      <span className="sim-chip">Stockouts {counters.stockouts}</span>
      <span className="sim-chip">Avg wait {counters.avg_wait_s} s</span>
      <span className="sim-chip">Trolleys busy {Math.round(counters.busy_pct)}%</span>
    </div>
  );
}

/* Inline SVG line chart (no chart library): one line per run plus a
   vertical playhead synced to the playback scrubber. */
function MiniChart({
  title,
  unit,
  before,
  after,
  max,
  shiftS,
  playS,
}: {
  title: string;
  unit: string;
  before: { t: number; v: number }[];
  after: { t: number; v: number }[];
  max: number;
  shiftS: number;
  playS: number;
}) {
  const W = 300;
  const H = 92;
  const PADL = 6;
  const PADR = 6;
  const PADT = 8;
  const PADB = 14;
  const px = (t: number) =>
    PADL + (W - PADL - PADR) * Math.min(1, shiftS > 0 ? t / shiftS : 0);
  const py = (v: number) =>
    PADT + (H - PADT - PADB) * (1 - Math.min(1, max > 0 ? v / max : 0));
  const line = (arr: { t: number; v: number }[]) =>
    arr.map((p) => `${px(p.t).toFixed(1)},${py(p.v).toFixed(1)}`).join(" ");
  const headX = px(playS);
  return (
    <figure className="mini-chart">
      <figcaption className="t-label">
        {title} <span className="mini-chart-unit">({unit})</span>
      </figcaption>
      <svg viewBox={`0 0 ${W} ${H}`} className="mini-chart-svg" role="img" aria-label={title}>
        <line x1={PADL} y1={H - PADB} x2={W - PADR} y2={H - PADB} className="mini-chart-axis" />
        <polyline points={line(before)} className="mini-chart-line before" />
        <polyline points={line(after)} className="mini-chart-line after" />
        <line x1={headX} y1={PADT} x2={headX} y2={H - PADB} className="mini-chart-playhead" />
        <text x={PADL} y={H - 3} className="mini-chart-tick">
          0:00
        </text>
        <text x={W - PADR} y={H - 3} textAnchor="end" className="mini-chart-tick">
          {fmtClock(shiftS)}
        </text>
      </svg>
    </figure>
  );
}

export default function WhatIf() {
  const [form, setForm] = useState<FormState>({
    trolleys: 2, // the default proposal: one more trolley than the floor has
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

  // replay playback state
  const [playS, setPlayS] = useState(0);
  const [playing, setPlaying] = useState(false);
  const [speed, setSpeed] = useState(10);
  const playRef = useRef(0);
  const runSeq = useRef(0); // guards the parallel explanation against re-runs
  const reducedMotion = useMemo(
    () =>
      typeof window !== "undefined" &&
      window.matchMedia("(prefers-reduced-motion: reduce)").matches,
    []
  );

  // the active floor: live racks and trolley positions from /state, plus
  // the current numbers and metrics (?explain=0: the numbers come back in
  // well under a second, the AI explanation is not needed here)
  useEffect(() => {
    apiGet<{ floor: FloorSize; layout?: LayoutInfo; racks: Rack[]; trolleys: Trolley[] }>("/state")
      .then((s) => {
        setCurrentFloor(s.floor);
        setPattern(s.layout?.name === "aisle" ? "aisle" : "side");
        setCurrentRacks(s.racks);
        setCurrentTrolleys(s.trolleys.map((t) => ({ id: t.id, x: t.x, y: t.y })));
      })
      .catch(() => {});
    apiPost<WhatIfResponse>("/whatif?explain=0", {})
      .then((r) => {
        setCurrentParams(r.before_params);
        setCurrentMetrics(r.before);
      })
      .catch(() => {});
  }, []);

  const shiftS = result?.timeline_after ? result.timeline_after.shift_minutes * 60 : 0;
  const hasTimelines = !!(result?.timeline_before && result?.timeline_after);

  function seek(s: number) {
    const v = Math.max(0, Math.min(shiftS, s));
    playRef.current = v;
    setPlayS(v);
  }

  // the rAF loop: the playhead advances at SPEED_SIM_S_PER_REAL_S * speed
  useEffect(() => {
    if (!playing || shiftS <= 0) return;
    let raf = 0;
    let last = performance.now();
    const step = (now: number) => {
      const dt = Math.min(0.25, (now - last) / 1000);
      last = now;
      const next = playRef.current + dt * SPEED_SIM_S_PER_REAL_S * speed;
      if (next >= shiftS) {
        playRef.current = shiftS;
        setPlayS(shiftS);
        setPlaying(false);
        return;
      }
      playRef.current = next;
      setPlayS(next);
      raf = requestAnimationFrame(step);
    };
    raf = requestAnimationFrame(step);
    return () => cancelAnimationFrame(raf);
  }, [playing, speed, shiftS]);

  function setField(key: keyof FormState, value: number) {
    setForm((f) => ({ ...f, [key]: value }));
  }

  function run() {
    const seq = ++runSeq.current;
    setRunning(true);
    setError(null);
    // fast path: metrics + timelines first, so the replay starts at once;
    // the AI explanation loads in parallel and drops into the report box
    apiPost<WhatIfResponse>("/whatif?explain=0", form)
      .then((r) => {
        if (seq !== runSeq.current) return;
        setResult(r);
        const end = (r.timeline_after?.shift_minutes ?? form.shift_minutes) * 60;
        if (reducedMotion) {
          // no auto-play: start parked at the end with the full report
          playRef.current = end;
          setPlayS(end);
          setPlaying(false);
        } else {
          playRef.current = 0;
          setPlayS(0);
          setPlaying(true);
        }
        apiPost<{ explain: string; source: string }>("/whatif/explain", {
          before_params: r.before_params,
          after_params: r.after_params,
          before: r.before,
          after: r.after,
        })
          .then((e) => {
            if (seq !== runSeq.current) return;
            setResult((prev) =>
              prev !== null && prev.timeline_after === r.timeline_after
                ? { ...prev, explain: e.explain, source: e.source }
                : prev
            );
          })
          .catch(() => {});
      })
      .catch(() => setError("Could not reach the warehouse laptop. Try again."))
      .finally(() => {
        if (seq === runSeq.current) setRunning(false);
      });
  }

  function togglePlay() {
    if (playing) {
      setPlaying(false);
      return;
    }
    if (playRef.current >= shiftS - 0.01) seek(0); // replay from the start
    setPlaying(true);
  }

  const proposed = useMemo(
    () => proposeLayout(pattern, currentFloor, currentRacks, form.racks, form.trolleys, form.cameras),
    [pattern, currentFloor, currentRacks, form.racks, form.trolleys, form.cameras]
  );

  const beforeFrame = result?.timeline_before ? frameAt(result.timeline_before, playS) : null;
  const afterFrame = result?.timeline_after ? frameAt(result.timeline_after, playS) : null;

  // the proposed card draws at the proposed floor's size (it grows wider
  // when the rack row does not fit); during the replay the timeline's own
  // floor is authoritative so racks and trolleys line up exactly
  const proposedFloor =
    afterFrame && result?.timeline_after?.floor ? result.timeline_after.floor : proposed.floor;
  const proposedRacks = afterFrame ? result!.timeline_after!.racks : proposed.racks;
  const beforeFloor =
    beforeFrame && result?.timeline_before?.floor ? result.timeline_before.floor : currentFloor;
  const beforeRacks = beforeFrame ? result!.timeline_before!.racks : currentRacks;
  const beforeStockFloor = result?.timeline_before?.reserve_floor ?? 2;
  const afterStockFloor = result?.timeline_after?.reserve_floor ?? form.reserve_floor;

  // chart series: stock on the pick face and trolley busy % per sample
  const series = useMemo(() => {
    const collect = (tl: Timeline | undefined) =>
      tl
        ? tl.samples.map((s) => ({
            t: s.t_s,
            stock: Object.values(s.stock).reduce(
              (acc, skus) => acc + Object.values(skus).reduce((a, v) => a + v, 0),
              0
            ),
            busy: s.counters.busy_pct,
          }))
        : [];
    const before = collect(result?.timeline_before);
    const after = collect(result?.timeline_after);
    const maxStock = Math.max(1, ...before.map((p) => p.stock), ...after.map((p) => p.stock));
    return { before, after, maxStock };
  }, [result]);

  // the Before/After report appears once the replay has reached the end
  const reportReady = !result || !hasTimelines || playS >= shiftS - 0.01;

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
            floor={beforeFloor}
            racks={beforeRacks}
            trolleys={beforeFrame ? beforeFrame.trolleys : currentTrolleys}
            cameras={[{ x: currentFloor.w / 2, y: currentFloor.h + 6, radius: Math.hypot(currentFloor.w, currentFloor.h) / 2 + 6 }]}
            rackStock={beforeFrame ? beforeFrame.stock : undefined}
            stockFloor={beforeStockFloor}
            pulse={beforeFrame?.pulse ?? null}
          />
          {beforeFrame && <CounterStrip counters={beforeFrame.counters} />}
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
                    <td>{metricText(key, currentMetrics[key as keyof Metrics])}</td>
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
            floor={proposedFloor}
            racks={proposedRacks}
            trolleys={afterFrame ? afterFrame.trolleys : proposed.trolleys}
            cameras={proposed.cameras}
            rackStock={afterFrame ? afterFrame.stock : undefined}
            stockFloor={afterStockFloor}
            pulse={afterFrame?.pulse ?? null}
          />
          {afterFrame && <CounterStrip counters={afterFrame.counters} />}
          <button type="button" className="btn btn-primary sim-run" disabled={running} onClick={run}>
            <Play size={16} /> {running ? "Simulating…" : "Run simulation"}
          </button>
        </section>
      </div>

      {error !== null && (
        <div className="t-body" style={{ color: "var(--danger)" }}>
          {error}
        </div>
      )}

      {result !== null && hasTimelines && (
        <div className="card playback-bar" role="group" aria-label="Replay controls">
          <button type="button" className="btn btn-primary" onClick={togglePlay}>
            {playing ? <Pause size={16} /> : <Play size={16} />}
            {playing ? "Pause" : playS >= shiftS - 0.01 ? "Replay" : "Play"}
          </button>
          <input
            type="range"
            className="playback-scrubber"
            aria-label="Replay position"
            min={0}
            max={Math.max(1, Math.round(shiftS))}
            step={1}
            value={Math.round(playS)}
            onChange={(e) => seek(Number(e.target.value))}
          />
          <span className="playback-time">
            {fmtClock(playS)} / {fmtClock(shiftS)}
          </span>
          <div className="speed-group" role="group" aria-label="Replay speed">
            {SPEEDS.map((sp) => (
              <button
                key={sp}
                type="button"
                className={`speed-btn${speed === sp ? " active" : ""}`}
                aria-pressed={speed === sp}
                onClick={() => setSpeed(sp)}
              >
                {sp}x
              </button>
            ))}
          </div>
        </div>
      )}

      {result !== null && hasTimelines && (
        <div className="card mini-charts-card">
          <div className="chart-legend">
            <span>
              <span className="legend-swatch before" /> Before (as-is)
            </span>
            <span>
              <span className="legend-swatch after" /> After (proposed)
            </span>
          </div>
          <div className="mini-charts">
            <MiniChart
              title="Stock on the pick face"
              unit="cartons"
              before={series.before.map((p) => ({ t: p.t, v: p.stock }))}
              after={series.after.map((p) => ({ t: p.t, v: p.stock }))}
              max={series.maxStock}
              shiftS={shiftS}
              playS={playS}
            />
            <MiniChart
              title="Trolleys busy"
              unit="%"
              before={series.before.map((p) => ({ t: p.t, v: p.busy }))}
              after={series.after.map((p) => ({ t: p.t, v: p.busy }))}
              max={100}
              shiftS={shiftS}
              playS={playS}
            />
          </div>
        </div>
      )}

      {result !== null && hasTimelines && !reportReady && (
        <p className="t-body" style={{ color: "var(--ink-muted)" }}>
          Replaying the shift — the comparison appears when it reaches the end.
        </p>
      )}

      {result !== null && reportReady && (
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
                  .filter((key) => key in result.before && key in result.after)
                  .map((key) => {
                    const dv = deltaFor(key, result.before, result.after);
                    return (
                      <tr key={key}>
                        <td>{METRIC_LABELS[key]}</td>
                        <td>{metricText(key, result.before[key as keyof Metrics])}</td>
                        <td>{metricText(key, result.after[key as keyof Metrics])}</td>
                        <td className={deltaClass(key, dv)}>{deltaFormat(key, dv)}</td>
                      </tr>
                    );
                  })}
              </tbody>
            </table>
          </div>
          <div className="card card-accent">
            <span className="t-body">
              {result.explain ? result.explain : "AI is analysing the result…"}
            </span>
            {result.explain && result.source === "hunyuan" && (
              <div className="ai-rec-caption">Powered by Tencent Hunyuan</div>
            )}
            {result.explain && result.source === "codebuddy" && (
              <div className="ai-rec-caption">AI by Tencent CodeBuddy</div>
            )}
          </div>
        </>
      )}
    </div>
  );
}
