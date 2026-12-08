/* Trolley drawer (design 3.5): id, status chip, zone, contents table (rows
   with 0 hidden), current task, last moves (max 5). No buttons. */

import { fmtSeconds, relTime } from "../format";
import type { MoveEntry } from "../state";
import type { Task, Trolley } from "../types";

interface Props {
  trolley: Trolley;
  tasks: Task[];
  moves: MoveEntry[];
  nowMs: number;
}

const CHIP_CLASS: Record<Trolley["status"], string> = {
  moving: "chip chip-moving",
  idle: "chip chip-idle",
  last_seen: "chip chip-last_seen",
};

const STATUS_WORD: Record<Trolley["status"], string> = {
  moving: "Moving",
  idle: "Idle",
  last_seen: "Last seen",
};

export default function TrolleyPanel({ trolley, tasks, moves, nowMs }: Props) {
  const contents = Object.entries(trolley.contents).filter(([, qty]) => qty > 0);
  const task = trolley.task_id ? tasks.find((t) => t.id === trolley.task_id) : undefined;
  const trolleyMoves = moves
    .filter((m) => m.srcLabel === trolley.id || m.dst === trolley.id)
    .slice(0, 5);

  return (
    <div className="drawer">
      <div className="drawer-title">
        <span className="t-title">{trolley.id}</span>
        <span className={CHIP_CLASS[trolley.status]}>
          {STATUS_WORD[trolley.status]}
          {trolley.status !== "moving" && ` ${fmtSeconds(Math.max(0, nowMs / 1000 - (trolley.status === "idle" ? trolley.moved_ts : trolley.last_seen_ts)))}`}
        </span>
        <span className="t-body" style={{ color: "var(--ink-muted)" }}>
          {trolley.zone ?? "—"}
        </span>
      </div>

      <h3 className="t-label" style={{ margin: "0 0 8px", color: "var(--ink-muted)" }}>
        Contents
      </h3>
      {contents.length === 0 ? (
        <div className="t-body" style={{ color: "var(--ink-muted)" }}>
          Empty
        </div>
      ) : (
        <table className="contents-table">
          <thead>
            <tr>
              <th>SKU</th>
              <th>Cartons</th>
            </tr>
          </thead>
          <tbody>
            {contents.map(([sku, qty]) => (
              <tr key={sku}>
                <td>{sku}</td>
                <td>{qty}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}

      <h3 className="t-label" style={{ margin: "16px 0 4px", color: "var(--ink-muted)" }}>
        Current task
      </h3>
      <div className="t-body">
        {task ? (
          <>
            {task.kind === "fetch" || task.kind === "move" || task.kind === "reorder"
              ? `${task.kind === "fetch" ? "Fetch" : task.kind === "move" ? "Move" : "Reorder"} ${task.qty} × ${task.sku} → ${task.dst}`
              : `Check ${trolley.id}`}
            {task.accepted_ts !== null && task.status === "accepted" && (
              <span className="t-small" style={{ color: "var(--ink-muted)" }}>
                {" "}
                · Accepted {relTime(task.accepted_ts, nowMs)}
              </span>
            )}
          </>
        ) : (
          <span style={{ color: "var(--ink-muted)" }}>No task</span>
        )}
      </div>

      <h3 className="t-label" style={{ margin: "16px 0 4px", color: "var(--ink-muted)" }}>
        Last moves
      </h3>
      {trolleyMoves.length === 0 ? (
        <div className="t-small" style={{ color: "var(--ink-muted)" }}>
          No moves yet
        </div>
      ) : (
        trolleyMoves.map((m, i) => (
          <div className="t-small" key={`${m.markerId}-${m.tsMs}-${i}`} style={{ padding: "4px 0" }}>
            {m.dst === trolley.id
              ? `+1 ${m.sku} from ${m.srcLabel}`
              : `−1 ${m.sku} to ${m.dst}`}{" "}
            · {relTime(m.tsMs / 1000, nowMs)}
          </div>
        ))
      )}
    </div>
  );
}
