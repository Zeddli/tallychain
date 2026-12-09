/* "Needs you now" cards (design 3.3): one card style for every kind.
   Cards with a recommended action first, then by rm_at_risk descending, then
   newest first. Max 5 visible, then "View all (n)". */

import { useState } from "react";
import { Check, Clock, EyeOff, OctagonPause, Sparkles, TriangleAlert } from "lucide-react";
import { apiPost } from "../api";
import { fmtPlace, fmtRM, relTime } from "../format";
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
  shortage: { icon: TriangleAlert, colour: "var(--delay)", tint: "var(--warn-tint)" },
};

function recommendation(a: Alert): string {
  switch (a.kind) {
    case "missing":
      return `Ask the runner to check ${fmtPlace(a.location)}.`;
    case "runout":
      return "Apply the plan to cover it before it runs out.";
    case "delay":
      return "Send a check, or move the trolley on.";
    case "check":
      return "Recount at the handover point.";
    case "shortage":
      return "Open the replenishment plan and move stock from the reserve rack.";
  }
}

interface ReplenishPlan {
  summary: string;
  steps: string[];
  explain: string;
  source: string;
}

const TASK_VERB: Record<Task["kind"], string> = {
  fetch: "Fetch",
  move: "Move",
  reorder: "Reorder",
  check: "Check",
  rebalance: "Move",
};

/* Where a check task should be sent for an alert: the alert's own location
   (a trolley id or a rack id). */
function checkTarget(a: Alert): { src: string; dst: string } {
  return { src: a.location, dst: a.location };
}

export default function AlertList({ alerts, tasks, nowMs, onHoverCard }: Props) {
  const [showAll, setShowAll] = useState(false);
  const sorted = [...alerts].sort(
    (a, b) => b.rm_at_risk - a.rm_at_risk || b.ts - a.ts
  );
  const visible = showAll ? sorted : sorted.slice(0, 5);

  const inProgress = tasks.filter(
    (t) => (t.status === "open" || t.status === "accepted")
  );
  const doneTasks = tasks.filter((t) => t.status === "done");

  function sendCheck(a: Alert) {
    const { src, dst } = checkTarget(a);
    apiPost("/tasks", { kind: "check", src, dst }).catch(() => undefined);
  }

  return (
    <>
      {visible.map((a) => (
        <AlertCardWrapper key={a.id} a={a} nowMs={nowMs} onHoverCard={onHoverCard} onSendCheck={sendCheck} />
      ))}
      {sorted.length > 5 && (
        <button type="button" className="btn btn-text" onClick={() => setShowAll((s) => !s)}>
          {showAll ? "Show fewer" : `View all (${sorted.length})`}
        </button>
      )}

      {inProgress.length > 0 && (
        <details>
          <summary className="t-label" style={{ color: "var(--ink-muted)", padding: "8px 0" }}>
            IN PROGRESS ({inProgress.length})
          </summary>
          {inProgress.map((t) => (
            <div className="task-line" key={t.id}>
              {TASK_VERB[t.kind]} {t.sku ? `${t.qty} × ${t.sku}` : ""} · {fmtPlace(t.src)} → {fmtPlace(t.dst)}
              <span className="t-small">
                {t.status === "accepted" && t.accepted_ts !== null
                  ? `Accepted ${relTime(t.accepted_ts, nowMs)}`
                  : "Sent to runner"}
              </span>
              {t.status === "open" && (
                <button
                  type="button"
                  className="btn btn-text"
                  onClick={() => apiPost(`/tasks/${t.id}/cancel`).catch(() => undefined)}
                >
                  Cancel
                </button>
              )}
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
            {TASK_VERB[t.kind]} {t.sku ? `${t.qty} × ${t.sku}` : ""} · {fmtPlace(t.src)} → {fmtPlace(t.dst)}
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
  onSendCheck,
}: {
  a: Alert;
  nowMs: number;
  onHoverCard: (alert: Alert | null) => void;
  onSendCheck: (a: Alert) => void;
}) {
  const style = KIND_STYLE[a.kind];
  const Icon = style.icon;
  const [why, setWhy] = useState(false);
  const [sent, setSent] = useState(false);
  // replenishment plan (shortage cards): fetched from POST /replenish/plan
  const [plan, setPlan] = useState<ReplenishPlan | null>(null);
  const [planLoading, setPlanLoading] = useState(false);

  function openPlan() {
    if (plan || planLoading) return;
    setPlanLoading(true);
    apiPost<ReplenishPlan>("/replenish/plan")
      .then(setPlan)
      .catch(() => setPlanLoading(false))
      .finally(() => setPlanLoading(false));
  }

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
        {a.kind === "shortage" ? (
          <button type="button" className="btn btn-primary" onClick={openPlan} disabled={planLoading}>
            {planLoading ? "AI is analysing…" : "Replenish plan"}
          </button>
        ) : sent ? (
          <span className="t-small" style={{ color: "var(--ok)", fontWeight: 600 }}>
            <Check size={16} color="var(--ok)" style={{ verticalAlign: "-3px" }} /> Sent to runner
          </span>
        ) : (
          <button
            type="button"
            className="btn btn-secondary"
            onClick={() => {
              onSendCheck(a);
              setSent(true);
            }}
          >
            Send check
          </button>
        )}
        <button type="button" className="btn btn-text" onClick={() => setWhy((w) => !w)}>
          Why?
        </button>
      </div>
      {plan && (
        <div className="why-expand">
          <div className="ai-rec-head">
            <Sparkles size={14} color="var(--primary)" />
            AI recommendation
          </div>
          <ul className="ai-rec-steps">
            {plan.steps.map((s, i) => (
              <li key={i}>{s}</li>
            ))}
          </ul>
          <div className="t-body ai-rec-text">{plan.explain}</div>
          {plan.source === "hunyuan" && (
            <div className="ai-rec-caption">Powered by Tencent Hunyuan</div>
          )}
          {plan.source === "codebuddy" && (
            <div className="ai-rec-caption">AI by Tencent CodeBuddy</div>
          )}
        </div>
      )}
      {why && (
        <div className="why-expand">
          The carton was seen here before and has not been seen since, while the
          number of cartons visible at this location dropped.
        </div>
      )}
    </div>
  );
}
