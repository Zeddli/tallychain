/* "Needs you now" cards (design 3.3): one card style for every kind.
   Cards with a recommended action first, then by rm_at_risk descending, then
   newest first. Max 5 visible, then "View all (n)". */

import { useState } from "react";
import { Check, Clock, EyeOff, OctagonPause, TriangleAlert } from "lucide-react";
import { apiPost } from "../api";
import { fmtRM, relTime } from "../format";
import type { Alert, Task } from "../types";

interface Props {
  alerts: Alert[];
  tasks: Task[];
  nowMs: number;
  onHoverCard: (alert: Alert | null) => void;
}

const KIND_STYLE: Record<
  Alert["kind"],
  { icon: typeof Clock; colour: string; tint: string }
> = {
  missing: { icon: TriangleAlert, colour: "var(--danger)", tint: "var(--danger-tint)" },
  runout: { icon: Clock, colour: "var(--danger)", tint: "var(--danger-tint)" },
  delay: { icon: OctagonPause, colour: "var(--delay)", tint: "var(--warn-tint)" },
  check: { icon: EyeOff, colour: "var(--warn)", tint: "var(--warn-tint)" },
};

function recommendation(a: Alert): string {
  switch (a.kind) {
    case "missing":
      return `Ask the runner to check ${a.location.startsWith("T") ? a.location : "the area"}.`;
    case "runout":
      return "Apply the plan to cover it before it runs out.";
    case "delay":
      return "Send a check, or move the trolley on.";
    case "check":
      return "Recount at the handover point.";
  }
}

const TASK_VERB: Record<Task["kind"], string> = {
  fetch: "Fetch",
  move: "Move",
  reorder: "Reorder",
  check: "Check",
  rebalance: "Move",
};

export default function AlertList({ alerts, tasks, nowMs, onHoverCard }: Props) {
  const [showAll, setShowAll] = useState(false);
  const sorted = [...alerts].sort(
    (a, b) => b.rm_at_risk - a.rm_at_risk || b.ts - a.ts
  );
  const visible = showAll ? sorted : sorted.slice(0, 5);

  const openTasks = tasks.filter((t) => t.status !== "done");
  const doneTasks = tasks.filter((t) => t.status === "done");

  return (
    <>
      {visible.map((a) => (
        <AlertCardWrapper key={a.id} a={a} nowMs={nowMs} onHoverCard={onHoverCard} />
      ))}
      {sorted.length > 5 && (
        <button type="button" className="btn btn-text" onClick={() => setShowAll((s) => !s)}>
          {showAll ? "Show fewer" : `View all (${sorted.length})`}
        </button>
      )}

      {openTasks.length > 0 && (
        <details>
          <summary className="t-label" style={{ color: "var(--ink-muted)", padding: "8px 0" }}>
            IN PROGRESS ({openTasks.length})
          </summary>
          {openTasks.map((t) => (
            <div className="task-line" key={t.id}>
              {TASK_VERB[t.kind]} {t.sku ? `${t.qty} × ${t.sku}` : ""} · {t.src} → {t.dst}
              <span className="t-small">
                {t.status === "accepted" && t.accepted_ts !== null
                  ? `Accepted ${relTime(t.accepted_ts, nowMs)}`
                  : "Sent to runner"}
              </span>
            </div>
          ))}
        </details>
      )}

      {doneTasks.length > 0 && (
        <details>
          <summary className="t-label" style={{ color: "var(--ink-muted)", padding: "8px 0" }}>
            DONE TODAY ({doneTasks.length})
          </summary>
          {doneTasks.map((t) => (
            <div className="task-line" key={t.id}>
              <Check size={16} color="var(--ok)" />
              {TASK_VERB[t.kind]} {t.sku ? `${t.qty} × ${t.sku}` : ""} · {t.src} → {t.dst}
              <span className="t-small">Done</span>
            </div>
          ))}
        </details>
      )}
    </>
  );
}

function AlertCardWrapper({
  a,
  nowMs,
  onHoverCard,
}: {
  a: Alert;
  nowMs: number;
  onHoverCard: (alert: Alert | null) => void;
}) {
  const style = KIND_STYLE[a.kind];
  const Icon = style.icon;
  const [why, setWhy] = useState(false);
  return (
    <div
      className="card card-accent alert-card"
      style={{ borderLeftColor: style.colour }}
      onMouseEnter={() => onHoverCard(a)}
      onMouseLeave={() => onHoverCard(null)}
      onFocus={() => onHoverCard(a)}
      onBlur={() => onHoverCard(null)}
      tabIndex={0}
    >
      <div className="headline">
        <Icon size={20} color={style.colour} style={{ flex: "none", marginTop: 2 }} />
        <span>{a.text}</span>
      </div>
      <div className="recommendation">{recommendation(a)}</div>
      <div className="meta">
        {a.rm_at_risk > 0 && `${fmtRM(a.rm_at_risk)} at risk · `}
        {relTime(a.ts, nowMs)}
      </div>
      <div className="actions">
        <button
          type="button"
          className="btn btn-secondary"
          onClick={() => {
            // A check task is created by the strategy plan (Task 6b); until it
            // exists this endpoint returns 501 and nothing happens.
            apiPost("/strategy/apply").catch(() => undefined);
          }}
        >
          Send check
        </button>
        <button type="button" className="btn btn-text" onClick={() => setWhy((w) => !w)}>
          Why?
        </button>
      </div>
      {why && (
        <div className="why-expand">
          The carton was seen here before and has not been seen since, while the
          number of cartons visible at this location dropped.
        </div>
      )}
    </div>
  );
}
