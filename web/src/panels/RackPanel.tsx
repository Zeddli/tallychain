/* Rack drawer (design 3.5): front-view drawing, shelves L4 → L1 top to
   bottom, SKU chips with counts, last movement per level, --danger left edge
   on a shelf with a run-out alert. */

import { fmtLocation, fmtPlace, relTime } from "../format";
import type { MoveEntry } from "../state";
import type { Alert, Carton } from "../types";

interface Props {
  name: string; // rack id ("RACK-A")
  cartons: Carton[];
  alerts: Alert[];
  moves: MoveEntry[];
  nowMs: number;
}

export default function RackPanel({ name, cartons, alerts, moves, nowMs }: Props) {
  const levels = [4, 3, 2, 1];
  const hasRunout = alerts.some(
    (a) => a.kind === "runout" && (a.location === name || a.location.startsWith(`${name}/`))
  );

  return (
    <div className="drawer">
      <div className="drawer-title">
        <span className="t-title">{fmtPlace(name)}</span>
        <span className="t-body" style={{ color: "var(--ink-muted)" }}>
          front view
        </span>
      </div>
      {levels.map((lvl) => {
        const here = cartons.filter(
          (c) => c.location === name && c.level === lvl && !c.missing
        );
        const counts = new Map<string, number>();
        for (const c of here) counts.set(c.sku, (counts.get(c.sku) ?? 0) + 1);
        const lastMove = moves.find((m) => m.srcLabel === `${name}/L${lvl}`);
        const runoutHere = alerts.some(
          (a) => a.kind === "runout" && a.location.startsWith(`${name}/L${lvl}`)
        );
        return (
          <div
            key={lvl}
            className="shelf"
            style={{
              borderLeftColor:
                runoutHere || (hasRunout && here.length === 0) ? "var(--danger)" : "var(--border)",
            }}
          >
            <div className="shelf-row">
              <strong className="t-label">Level {lvl}</strong>
              {here.length === 0 && (
                <span className="t-small" style={{ color: "var(--ink-muted)" }}>
                  empty
                </span>
              )}
              {[...counts.entries()].map(([sku, qty]) => (
                <span key={sku} className="sku-chip">
                  {sku} × {qty}
                </span>
              ))}
            </div>
            {lastMove && (
              <div className="t-small" style={{ color: "var(--ink-muted)", marginTop: 4 }}>
                −1 {lastMove.sku} from {fmtLocation(name, lvl)} to {lastMove.dst} ·{" "}
                {relTime(lastMove.tsMs / 1000, nowMs)}
              </div>
            )}
          </div>
        );
      })}
    </div>
  );
}
