/* The plan card (design 3.3): current strategy plan, actions in priority
   order with reasons, before → after score, Why? expansion, Apply plan.
   Shows "No plan yet" until Task 6b exists. */

import { useState } from "react";
import { apiPost } from "../api";
import { fmtPlace, fmtRM } from "../format";
import { store } from "../state";
import type { PlanState } from "../state";

const ACTION_VERB: Record<string, string> = {
  fetch: "Fetch",
  move: "Move",
  reorder: "Reorder",
  check: "Check",
  rebalance: "Move",
};

function fmtScore(score: Record<string, number>): string {
  const risk = score["stockout_risk_min"] ?? 0;
  const rm = score["rm_at_risk"] ?? 0;
  return `Stock-out risk ${Math.round(risk)} min · ${fmtRM(rm)} at risk`;
}

export default function StrategyPanel({ planState }: { planState: PlanState | null }) {
  const [why, setWhy] = useState(false);
  if (planState === null) {
    return (
      <div className="card">
        <div className="recommendation" style={{ color: "var(--ink-muted)" }}>
          No plan yet
        </div>
        <div className="meta t-small" style={{ color: "var(--ink-muted)" }}>
          TallyChain will suggest fetch, move and reorder actions here when stock
          needs balancing.
        </div>
      </div>
    );
  }
  const plan = planState.plan;
  return (
    <div className="card card-accent" style={{ borderLeftColor: "var(--primary)" }}>
      <div className="headline t-body" style={{ fontWeight: 600 }}>
        Plan: {plan.actions.length} action{plan.actions.length === 1 ? "" : "s"}
      </div>
      {planState.applied && (
        <div className="meta" style={{ color: "var(--ok)", fontWeight: 600 }}>
          {plan.auto_applied ? "Auto-sent to runner" : "Sent to runner"}
        </div>
      )}
      <ol style={{ margin: "8px 0 0 20px", padding: 0 }}>
        {plan.actions.map((t, i) => (
          <li key={t.id ?? i} style={{ fontSize: "var(--t-body-size)", lineHeight: "var(--t-body-lh)" }}>
            {ACTION_VERB[t.kind]} {t.sku ? `${t.qty} × ${t.sku} ` : ""}
            {fmtPlace(t.src)} → {fmtPlace(t.dst)}
            {plan.reasons[i] && (
              <div className="t-small" style={{ color: "var(--ink-muted)" }}>
                {plan.reasons[i]}
              </div>
            )}
          </li>
        ))}
      </ol>
      <div className="actions" style={{ marginTop: 12 }}>
        {!planState.applied && (
          <button
            type="button"
            className="btn btn-primary"
            onClick={() =>
              apiPost("/strategy/apply")
                .then(() => store.markPlanApplied())
                .catch(() => undefined)
            }
          >
            Apply plan
          </button>
        )}
        <button type="button" className="btn btn-text" onClick={() => setWhy((w) => !w)}>
          Why?
        </button>
      </div>
      {why && (
        <div className="why-expand">
          <div>{plan.reasons.join(" ")}</div>
          <div style={{ marginTop: 4 }}>
            {fmtScore(plan.score_before)} → {fmtScore(plan.score_after)}
          </div>
        </div>
      )}
    </div>
  );
}
