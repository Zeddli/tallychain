/* Lightweight top-down floor plan (SVG) shared by the what-if page: floor
   with a subtle grid, rack rectangles with labels, trolley markers and
   camera icons with their coverage circles. 1 unit = 1 cm via viewBox.
   The dashboard's 3D map stays the rich renderer; this one is for quick
   floor-plan comparison, so it shares no three.js code. */

import type { FloorSize, Rack } from "../types";

export interface PlanTrolley {
  id: string;
  x: number;
  y: number;
}

export interface PlanCamera {
  x: number;
  y: number;
  radius: number;
}

const PAD = 10;

export default function FloorPlan({
  floor,
  racks,
  trolleys = [],
  cameras = [],
}: {
  floor: FloorSize;
  racks: Rack[];
  trolleys?: PlanTrolley[];
  cameras?: PlanCamera[];
}) {
  const vb = `${-PAD} ${-PAD} ${floor.w + 2 * PAD} ${floor.h + 2 * PAD}`;
  const gridX: number[] = [];
  for (let x = 10; x < floor.w; x += 10) gridX.push(x);
  const gridY: number[] = [];
  for (let y = 10; y < floor.h; y += 10) gridY.push(y);
  return (
    <svg
      className="floorplan"
      viewBox={vb}
      role="img"
      aria-label={`Floor plan ${Math.round(floor.w)} by ${Math.round(floor.h)} centimetres`}
    >
      <rect x={0} y={0} width={floor.w} height={floor.h} className="fp-floor" />
      {gridX.map((x) => (
        <line key={`gx${x}`} x1={x} y1={0} x2={x} y2={floor.h} className="fp-grid" />
      ))}
      {gridY.map((y) => (
        <line key={`gy${y}`} x1={0} y1={y} x2={floor.w} y2={y} className="fp-grid" />
      ))}
      {cameras.map((c, i) => (
        <g key={`c${i}`}>
          <circle cx={c.x} cy={c.y} r={c.radius} className="fp-coverage" />
          <circle cx={c.x} cy={c.y} r={2.4} className="fp-cam" />
          <text x={c.x} y={c.y - 3.6} className="fp-small-label">
            CAM {i + 1}
          </text>
        </g>
      ))}
      {racks.map((r) => (
        <g key={r.id}>
          <rect
            x={r.x - r.w / 2}
            y={r.y - r.h / 2}
            width={r.w}
            height={r.h}
            rx={1}
            className="fp-rack"
          />
          <text x={r.x} y={r.y + 1.4} className="fp-label">
            {r.id.replace("RACK-", "")}
          </text>
        </g>
      ))}
      {trolleys.map((t) => (
        <g key={t.id}>
          <rect x={t.x - 7} y={t.y - 5} width={14} height={10} rx={2} className="fp-trolley" />
          <text x={t.x} y={t.y + 1.3} className="fp-small-label">
            {t.id}
          </text>
        </g>
      ))}
    </svg>
  );
}
