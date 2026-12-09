/* /runner — one task, full screen (design section 5).
   Flow: Start shift -> Waiting -> New task (vibrate + beep) -> Accept ->
   Doing -> Done flash (1.5 s) -> Waiting. Only the newest open task is
   shown; reorder tasks are supplier work, never runner work. */

import { useEffect, useMemo, useRef, useState } from "react";
import { Check, ChevronLeft, Clock, WifiOff } from "lucide-react";
import { apiPost } from "../api";
import { fmtPlace, fmtSeconds } from "../format";
import { store, useTally } from "../state";
import type { Rack, Trolley as TrolleyState } from "../types";

type Phase = "start" | "waiting" | "done-flash";

/* floor plan fallback size in cm (/state "floor" overrides it) */
const FALLBACK_W = 120;
const FALLBACK_H = 75;

function beep(audio: AudioContext | null) {
  if (audio === null) return;
  try {
    const osc = audio.createOscillator();
    const gain = audio.createGain();
    osc.frequency.value = 880;
    gain.gain.value = 0.2;
    osc.connect(gain).connect(audio.destination);
    osc.start();
    osc.stop(audio.currentTime + 0.2);
  } catch {
    /* sound is best-effort */
  }
}

function pointFor(
  ref: string,
  trolleys: TrolleyState[],
  racks: Rack[],
  floor: { w: number; h: number }
): { x: number; y: number } {
  const t = trolleys.find((t) => t.id === ref);
  if (t) return { x: t.x, y: t.y };
  const r = racks.find((r) => r.id === ref);
  if (r) return { x: r.x, y: r.y };
  return { x: floor.w / 2, y: floor.h / 2 };
}

/* Flat top-down mini map with the floor outline, the racks and the
   route from src to dst. */
function MiniMap({
  src,
  dst,
  trolleys,
  racks,
  floor,
}: {
  src: string;
  dst: string;
  trolleys: TrolleyState[];
  racks: Rack[];
  floor: { w: number; h: number };
}) {
  const from = pointFor(src, trolleys, racks, floor);
  const to = pointFor(dst, trolleys, racks, floor);
  return (
    <svg className="mini-map" viewBox={`-4 -4 ${floor.w + 8} ${floor.h + 8}`} aria-hidden="true">
      <rect
        x={0}
        y={0}
        width={floor.w}
        height={floor.h}
        fill="var(--surface-sunk)"
        stroke="var(--border)"
        strokeWidth={0.8}
      />
      {racks.map((r) => {
        const hw = (r.w ?? 30) / 2;
        const hd = (r.h ?? 14) / 2;
        return (
          <g key={r.id}>
            <rect
              x={r.x - hw}
              y={r.y - hd}
              width={hw * 2}
              height={hd * 2}
              fill="var(--rack)"
              stroke="var(--border)"
              strokeWidth={0.6}
            />
            <text
              x={r.x}
              y={r.y - hd - 1.5}
              textAnchor="middle"
              fontSize={4}
              fontWeight={600}
              fill="var(--ink)"
            >
              {fmtPlace(r.id)}
            </text>
          </g>
        );
      })}
      <line x1={from.x} y1={from.y} x2={to.x} y2={to.y} stroke="var(--primary)" strokeWidth={1.2} strokeDasharray="3 2" />
      <circle cx={from.x} cy={from.y} r={2.5} fill="var(--primary)" />
      <circle cx={to.x} cy={to.y} r={2.5} fill="none" stroke="var(--primary)" strokeWidth={1} />
    </svg>
  );
}

export default function Runner() {
  const tally = useTally();
  const [phase, setPhase] = useState<Phase>("start");
  const [acceptedTaskId, setAcceptedTaskId] = useState<string | null>(null);
  const [nowMs, setNowMs] = useState(Date.now());
  const audioRef = useRef<AudioContext | null>(null);
  const seenTaskIds = useRef<Set<string>>(new Set());

  useEffect(() => {
    store.connect();
    const i = window.setInterval(() => setNowMs(Date.now()), 500);
    return () => window.clearInterval(i);
  }, []);

  const tasks = tally.data?.tasks ?? [];
  const trolleys = tally.data?.trolleys ?? [];
  const racks = tally.data?.racks ?? [];

  // Runnable work: fetch/move/check/rebalance that is open, or accepted by me.
  const runnable = useMemo(
    () =>
      tasks
        .filter((t) => t.kind !== "reorder" && t.status !== "cancelled" && t.status !== "done")
        .filter((t) => t.status === "open" || t.id === acceptedTaskId)
        .sort((a, b) => b.ts - a.ts),
    [tasks, acceptedTaskId]
  );
  const current = runnable[0] ?? null;
  const queuedMore = Math.max(0, runnable.length - 1);

  // New task since start shift: vibrate 300 ms and beep.
  useEffect(() => {
    if (phase === "start") return;
    for (const t of tasks) {
      if (t.kind !== "reorder" && t.status === "open" && !seenTaskIds.current.has(t.id)) {
        seenTaskIds.current.add(t.id);
        if (current !== null && t.id === current.id) {
          navigator.vibrate?.(300);
          beep(audioRef.current);
        }
      }
    }
  }, [tasks, phase, current]);

  function startShift() {
    // Browsers block sound until one tap; create the context here.
    try {
      audioRef.current = new AudioContext();
      beep(audioRef.current);
    } catch {
      /* vibration still works */
    }
    navigator.vibrate?.(100);
    for (const t of tasks) seenTaskIds.current.add(t.id);
    setPhase("waiting");
  }

  function accept() {
    if (current === null) return;
    apiPost(`/tasks/${current.id}/accept`)
      .then(() => setAcceptedTaskId(current.id))
      .catch(() => undefined);
  }

  function markDone() {
    if (current === null) return;
    apiPost(`/tasks/${current.id}/done`)
      .then(() => {
        setAcceptedTaskId(null);
        setPhase("done-flash");
        window.setTimeout(() => setPhase("waiting"), 1500);
      })
      .catch(() => undefined);
  }

  if (phase === "start") {
    return (
      <div className="phone-page">
        <div className="runner-start">
          <h1 className="t-title">TallyChain Runner</h1>
          <p className="t-body" style={{ color: "var(--ink-muted)" }}>
            Your tasks appear here. The phone buzzes when there is one.
          </p>
          <button type="button" className="btn btn-primary phone-primary" onClick={startShift}>
            Start shift
          </button>
        </div>
      </div>
    );
  }

  if (phase === "done-flash") {
    return (
      <div className="phone-page done-flash">
        <Check size={72} color="var(--ok)" />
        <span className="t-title">Done. Nice.</span>
      </div>
    );
  }

  const doing = current !== null && current.status === "accepted";
  const ageSec = current === null ? 0 : Math.max(0, (nowMs - current.ts * 1000) / 1000);
  const late = doing && ageSec > 90; // TASK_ETA_S
  const skuLine = current?.sku ? `${current.qty} × ${current.sku}` : "";
  const srcIsTrolley = current !== null && /^T\d$/.test(current.src);

  return (
    <div className="phone-page">
      {tally.status !== "live" && (
        <div className="banner-warn">
          <WifiOff size={20} /> Offline. Reconnecting…
        </div>
      )}
      {current === null ? (
        <div className="runner-waiting">
          <Check size={56} color="var(--ok)" />
          <span className="t-title">No tasks right now</span>
          <span className="t-body" style={{ color: "var(--ink-muted)" }}>
            Your phone will buzz when there is one.
          </span>
        </div>
      ) : (
        <div className="runner-card">
          <div className="runner-header">
            <span className="t-label" style={{ color: doing ? "var(--primary)" : "var(--ink)" }}>
              {doing ? "IN PROGRESS" : "NEW TASK"}
            </span>
            <span className="t-small runner-age" style={{ color: late ? "var(--warn)" : "var(--ink-muted)" }}>
              {late && <Clock size={14} style={{ verticalAlign: "-2px" }} />}{" "}
              {fmtSeconds(ageSec)}
            </span>
          </div>
          <div className="t-display">{skuLine || current.kind}</div>
          <div className="t-title">from {fmtPlace(current.src)}</div>
          <div className="t-title">to {fmtPlace(current.dst)}</div>
          <MiniMap
            src={current.src}
            dst={current.dst}
            trolleys={trolleys}
            racks={racks}
            floor={tally.data?.floor ?? { w: FALLBACK_W, h: FALLBACK_H }}
          />
          {queuedMore > 0 && (
            <div className="t-small" style={{ color: "var(--ink-muted)" }}>
              +{queuedMore} more after this
            </div>
          )}
          <div className="runner-actions">
            {doing ? (
              <>
                <button type="button" className="btn btn-primary phone-primary" onClick={markDone}>
                  Mark as done
                </button>
                {srcIsTrolley && (
                  <div className="t-body" style={{ color: "var(--ink-muted)" }}>
                    Or press the button on {current.src}.
                  </div>
                )}
              </>
            ) : (
              <button type="button" className="btn btn-primary phone-primary" onClick={accept}>
                Accept task
              </button>
            )}
          </div>
        </div>
      )}
      <button type="button" className="btn btn-text runner-back" onClick={() => setPhase("start")}>
        <ChevronLeft size={20} /> End shift
      </button>
    </div>
  );
}
