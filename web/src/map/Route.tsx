/* Dashed arrow from src to dst for applied tasks (design 3.4 layer 4),
   reused for the search route from STAGING (dashed) and other segments. */

export interface Pt {
  sx: number;
  sy: number;
}

interface Props {
  from: Pt;
  to: Pt;
  label?: string;
  dashed?: boolean;
}

export default function Route({ from, to, label, dashed = true }: Props) {
  const dx = to.sx - from.sx;
  const dy = to.sy - from.sy;
  const len = Math.hypot(dx, dy) || 1;
  const ux = dx / len;
  const uy = dy / len;
  // stop short of the target so the arrowhead lands on it
  const endX = to.sx - ux * 3;
  const endY = to.sy - uy * 3;
  const tipX = to.sx;
  const tipY = to.sy;
  const baseX = tipX - ux * 2.4;
  const baseY = tipY - uy * 2.4;
  const px = -uy;
  const py = ux;
  const arrow = `${tipX},${tipY} ${baseX + px * 1.2},${baseY + py * 1.2} ${baseX - px * 1.2},${baseY - py * 1.2}`;
  const midX = (from.sx + endX) / 2 + py * 2.5;
  const midY = (from.sy + endY) / 2 - px * 2.5;

  return (
    <g>
      <line
        x1={from.sx}
        y1={from.sy}
        x2={endX}
        y2={endY}
        stroke="var(--primary)"
        strokeWidth={dashed ? 0.4 : 0.6}
        strokeDasharray={dashed ? "1.6 1.2" : undefined}
        markerEnd="none"
      />
      <polygon points={arrow} fill="var(--primary)" />
      {label && (
        <text
          x={midX}
          y={midY}
          textAnchor="middle"
          fontSize={2.6}
          fontWeight={600}
          fill="var(--primary)"
          stroke="var(--surface)"
          strokeWidth={0.5}
          paintOrder="stroke"
        >
          {label}
        </text>
      )}
    </g>
  );
}
