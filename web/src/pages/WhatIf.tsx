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
  racks: Rack[];
  samples: TimelineSample[];
}

interface WhatIfResponse {
  before_params: Record<string, number>;
  after_params: Record<string, number>;
  before: Metrics;
  after: Metrics;
  deltas: Record<string, number>;
  explain: string;
  source: string;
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

  // replay playback state
  const [playS, setPlayS] = useState(0);
  const [playing, setPlaying] = useState(false);
  const [speed, setSpeed] = useState(10);
  const playRef = useRef(0);
  const reducedMotion = useMemo(
    () =>
      typeof window !== "undefined" &&
      window.matchMedia("(prefers-reduced-motion: reduce)").matches,
    []
  );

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
    setRunning(true);
    setError(null);
    apiPost<WhatIfResponse>("/whatif", form)
      .then((r) => {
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
      })
      .catch(() => setError("Could not reach the warehouse laptop. Try again."))
      .finally(() => setRunning(false));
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
    () => proposeLayout(pattern, currentFloor, form.racks, form.trolleys, form.cameras),
    [pattern, currentFloor, form.racks, form.trolleys, form.cameras]
  );

  const beforeFrame = result?.timeline_before ? frameAt(result.timeline_before, playS) : null;
  const afterFrame = result?.timeline_after ? frameAt(result.timeline_after, playS) : null;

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
            floor={currentFloor}
            racks={beforeFrame ? result!.timeline_before!.racks : currentRacks}
            trolleys={beforeFrame ? beforeFrame.trolleys : currentTrolleys}
            cameras={[{ x: currentFloor.w / 2, y: currentFloor.h + 6, radius: Math.hypot(currentFloor.w, currentFloor.h) / 2 + 6 }]}
            rackStock={beforeFrame ? beforeFrame.stock : undefined}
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
            racks={afterFrame ? result!.timeline_after!.racks : proposed.racks}
            trolleys={afterFrame ? afterFrame.trolleys : proposed.trolleys}
            cameras={proposed.cameras}
            rackStock={afterFrame ? afterFrame.stock : undefined}
            pulse={afterFrame?.pulse ?? null}
          />
          {afterFrame && <CounterStrip counters={afterFrame.counters} />}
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
