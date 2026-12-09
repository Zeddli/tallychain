/* Dashed arrow from src to dst for applied tasks (design 3.4 layer 4),
   reused for missing segments (red) and the search route (dashed). */

export interface Pt {
  sx: number;
  sy: number;
}

interface Props {
  from: Pt;
  to: Pt;
  label?: string;
  dashed?: boolean;
  color?: string;
  /* perpendicular label offset in viewBox units (sign flips the side) */
  labelOffset?: number;
}

export default function Route({
  from,
  to,
  label,
  dashed = true,
  color = "var(--primary)",
  labelOffset = 2.5,
}: Props) {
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
  const midX = (from.sx + endX) / 2 + py * labelOffset;
  const midY = (from.sy + endY) / 2 - px * labelOffset;

  return (
    <g>
      <line
        x1={from.sx}
        y1={from.sy}
        x2={endX}
        y2={endY}
        stroke={color}
        strokeWidth={dashed ? 0.4 : 0.6}
        strokeDasharray={dashed ? "1.6 1.2" : undefined}
        markerEnd="none"
      />
      <polygon points={arrow} fill={color} />
      {label && (
        <text
          x={midX}
          y={midY}
          textAnchor="middle"
          fontSize={2.6}
          fontWeight={600}
          fill={color}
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
