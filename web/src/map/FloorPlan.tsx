/* Lightweight top-down floor plan (SVG) shared by the what-if page: floor
   with a subtle grid, rack rectangles with labels (plus an optional stock
   bar and a pulse for a stockout or a missed detection), trolley markers
   coloured by their simulation state (with a carton badge while loaded) and
   camera icons with their coverage circles. 1 unit = 1 cm via viewBox.
   The dashboard's 3D map stays the rich renderer; this one is for quick
   floor-plan comparison, so it shares no three.js code. */

import type { FloorSize, Rack } from "../types";

export type PlanTrolleyState = "idle" | "to_rack" | "loaded" | "returning";

export interface PlanTrolley {
  id: string;
  x: number;
  y: number;
  state?: PlanTrolleyState;
}

export interface PlanCamera {
  x: number;
  y: number;
  radius: number;
}

export interface PlanPulse {
  rack: string;
  kind: "stockout" | "missed_detection";
  /** identity of the event, so a repeat pulse restarts its animation */
  key: string;
}

const PAD = 10;
const STOCK_CAPACITY = 24; // pick-face cartons a rack holds (simulator)

export default function FloorPlan({
  floor,
  racks,
  trolleys = [],
  cameras = [],
  rackStock,
  pulse,
}: {
  floor: FloorSize;
  racks: Rack[];
  trolleys?: PlanTrolley[];
  cameras?: PlanCamera[];
  /** current cartons per rack id, drawn as a bar that drains and refills */
  rackStock?: Record<string, number>;
  /** transient highlight on one rack (stockout = red, missed = grey "?") */
  pulse?: PlanPulse | null;
}) {
  const vb = `${-PAD} ${-PAD} ${floor.w + 2 * PAD} ${floor.h + 2 * PAD}`;
  const gridX: number[] = [];
  for (let x = 10; x < floor.w; x += 10) gridX.push(x);
  const gridY: number[] = [];
  for (let y = 10; y < floor.h; y += 10) gridY.push(y);
  const pulseRack = pulse ? racks.find((r) => r.id === pulse.rack) : undefined;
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
      {racks.map((r) => {
        const stock = rackStock?.[r.id];
        const frac =
          stock === undefined ? 0 : Math.max(0, Math.min(1, stock / STOCK_CAPACITY));
        const stockCls =
          stock === undefined
            ? ""
            : stock <= 0
              ? " fp-stockbar fp-stock-empty"
              : frac < 0.25
                ? " fp-stockbar fp-stock-low"
                : " fp-stockbar";
        return (
          <g key={r.id}>
            <rect
              x={r.x - r.w / 2}
              y={r.y - r.h / 2}
              width={r.w}
              height={r.h}
              rx={1}
              className="fp-rack"
            />
            {stockCls !== "" && (
              <rect
                x={r.x - r.w / 2 + 0.8}
                y={r.y + r.h / 2 - 2.2}
                width={Math.max(0, (r.w - 1.6) * frac)}
                height={1.6}
                rx={0.5}
                className={stockCls}
              />
            )}
            <text x={r.x} y={r.y + 1.4} className="fp-label">
              {r.id.replace("RACK-", "")}
            </text>
          </g>
        );
      })}
      {pulse && pulseRack !== undefined && pulse.kind === "stockout" && (
        <rect
          key={pulse.key}
          x={pulseRack.x - pulseRack.w / 2}
          y={pulseRack.y - pulseRack.h / 2}
          width={pulseRack.w}
          height={pulseRack.h}
          rx={1}
          className="fp-pulse-stockout"
        />
      )}
      {pulse && pulseRack !== undefined && pulse.kind === "missed_detection" && (
        <text key={pulse.key} x={pulseRack.x} y={pulseRack.y - pulseRack.h / 2 - 1} className="fp-pulse-missed">
          ?
        </text>
      )}
      {trolleys.map((t) => (
        <g key={t.id}>
          <rect
            x={t.x - 7}
            y={t.y - 5}
            width={14}
            height={10}
            rx={2}
            className={`fp-trolley${t.state ? ` fp-tst-${t.state}` : ""}`}
          />
          {t.state === "loaded" && (
            <rect x={t.x - 2.2} y={t.y - 8.8} width={4.4} height={3.4} rx={0.6} className="fp-carton-badge" />
          )}
          <text x={t.x} y={t.y + 1.3} className="fp-small-label">
            {t.id}
          </text>
        </g>
      ))}
    </svg>
  );
}
