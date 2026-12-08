/* Trolley icon on the map (design 3.4): rounded square in the status colour,
   trolley id inside, carton count badge, one-line status label underneath.
   Stalled trolleys get an extra orange ring (from a delay alert). */

import { type KeyboardEvent as ReactKeyboardEvent } from "react";
import { fmtSeconds } from "../format";
import type { Trolley as TrolleyState } from "../types";
import { project } from "./projection";

interface Props {
  trolley: TrolleyState;
  selected: boolean;
  highlighted: boolean;
  stalledFor: number | null;
  treatAsLastSeen: boolean;
  nowMs: number;
  onSelect: (id: string) => void;
}

const SIZE = 6.4; // viewBox units (~32 px on the reference screen)
// transparent hit rect: >= 44 x 44 px on screen (design 2.6 tap-target rule)
const HIT = 10;

export default function Trolley({
  trolley,
  selected,
  highlighted,
  stalledFor,
  treatAsLastSeen,
  nowMs,
  onSelect,
}: Props) {
  const { sx, sy } = project(trolley.x, trolley.y, 1);
  const nowSec = nowMs / 1000;
  const status = treatAsLastSeen ? "last_seen" : trolley.status;
  const idleSec = Math.max(0, nowSec - trolley.moved_ts);
  const unseenSec = Math.max(0, nowSec - trolley.last_seen_ts);
  const count = Object.values(trolley.contents).reduce((a, b) => a + b, 0);

  let fill = "var(--moving)";
  let stroke = "none";
  let textFill = "#fff";
  let label = "Moving";
  let labelFill = "var(--ink-muted)";
  if (status === "idle") {
    fill = "var(--idle)";
    label = `Idle ${fmtSeconds(idleSec)}`;
  } else if (status === "last_seen") {
    fill = "#fff";
    stroke = "var(--warn)";
    textFill = "var(--warn)";
    label = `Last seen ${fmtSeconds(unseenSec)} ago`;
  }
  if (stalledFor !== null) {
    label = `Stalled ${fmtSeconds(stalledFor)}`;
    labelFill = "var(--delay)";
  }

  const statusWord =
    status === "moving" ? "moving" : status === "idle" ? `idle ${fmtSeconds(idleSec)}` : `last seen ${fmtSeconds(unseenSec)} ago`;
  const skuTooltip = Object.entries(trolley.contents)
    .map(([sku, qty]) => `${sku} × ${qty}`)
    .join("\n");

  const half = SIZE / 2;

  function onKey(e: ReactKeyboardEvent<SVGGElement>) {
    if (e.key === "Enter" || e.key === " ") {
      e.preventDefault();
      onSelect(trolley.id);
    }
  }

  return (
    <g
      className="trolley-anim"
      style={{ transform: `translate(${sx}px, ${sy}px)` }}
      role="button"
      tabIndex={0}
      aria-label={`${trolley.id}, ${statusWord}, ${count} cartons`}
      onClick={() => onSelect(trolley.id)}
      onKeyDown={onKey}
    >
      <title>{skuTooltip ? `${trolley.id}\n${skuTooltip}` : trolley.id}</title>
      <rect
        x={-HIT / 2}
        y={-HIT / 2}
        width={HIT}
        height={HIT}
        fill="transparent"
        stroke="none"
      />
      {highlighted && (
        <circle r={half + 2.5} fill="var(--primary-tint)" stroke="none" />
      )}
      {selected && (
        <circle r={half + 2} fill="none" stroke="var(--primary)" strokeWidth={0.6} />
      )}
      {stalledFor !== null && (
        <circle r={half + 1.2} fill="none" stroke="var(--delay)" strokeWidth={0.6} />
      )}
      <rect
        x={-half}
        y={-half}
        width={SIZE}
        height={SIZE}
        rx={1.6}
        fill={fill}
        stroke={stroke}
        strokeWidth={stroke === "none" ? 0 : 0.5}
        strokeDasharray={stroke === "none" ? undefined : "1.2 0.8"}
      />
      <text
        textAnchor="middle"
        dy={1.4}
        fontSize={2.8}
        fontWeight={700}
        fill={textFill}
        style={{ pointerEvents: "none" }}
      >
        {trolley.id}
      </text>
      {count > 0 && (
        <>
          <circle cx={half * 0.95} cy={-half * 0.95} r={2.1} fill="#fff" stroke="var(--border)" strokeWidth={0.2} />
          <text
            x={half * 0.95}
            y={-half * 0.95 + 0.8}
            textAnchor="middle"
            fontSize={2.4}
            fontWeight={600}
            fill="var(--ink)"
            style={{ pointerEvents: "none" }}
          >
            {count}
          </text>
        </>
      )}
      <text
        textAnchor="middle"
        y={half + 3}
        fontSize={2.6}
        fontWeight={500}
        fill={labelFill}
        style={{ pointerEvents: "none" }}
      >
        {label}
      </text>
    </g>
  );
}
