/* Isometric floor map. Layers bottom to top: board outline, racks with
   level bars, task arrows, missing segments, search route, trolleys.
   The map is grey by default; colour appears only on things that need
   attention. Run-out racks get a steady red outline plus one pulse.

   No zones: the floor plan is the board outline, the two racks at their
   live positions and open floor. Every arrow carries one label; labels
   shift sideways to avoid colliding, and only one label occupies a spot. */

import { useMemo } from "react";
import { EyeOff, MoveRight, Pause, TriangleAlert } from "lucide-react";
import type { Alert, Carton, Rack, Task, Trolley as TrolleyState } from "../types";
import Route, { type Pt } from "./Route";
import Trolley from "./Trolley";
import { BOARD_H_CM, BOARD_W_CM, MAP_VIEWBOX, project } from "./projection";

interface Props {
  trolleys: TrolleyState[];
  cartons: Carton[];
  alerts: Alert[];
  tasks: Task[];
  racks: Rack[];
  paused: boolean;
  nowMs: number;
  /* demand rate per rack (cartons/min) from the 1 Hz forecast; colours the
     rack level bars: --danger-fill below RUNOUT_ALERT_MIN, --warn-fill below
     COVER_MIN, --idle otherwise (design 3.4 layer 3) */
  forecastByRack: Record<string, number>;
  selectedTrolleyId: string | null;
  highlightIds: Set<string>;
  /* extra dashed route (e.g. board centre → first search result), in
     projected pts */
  extraRoute?: { from: Pt; to: Pt } | null;
  onSelectTrolley: (id: string) => void;
  onSelectRack: (id: string) => void;
}

// mirror backend/app/config.py demo thresholds
const COVER_MIN = 30;
const RUNOUT_ALERT_MIN = 15;

/* rack footprint in cm: 26 wide x 14 deep, centred on the rack position */
const RACK_HALF_W = 13;
const RACK_HALF_D = 7;
const FACE_H = 9;

function barFill(count: number, ratePerMin: number): string {
  if (count <= 0) return "var(--surface-sunk)";
  if (ratePerMin <= 0) return "var(--idle)";
  const minutes = count / ratePerMin;
  if (minutes < RUNOUT_ALERT_MIN) return "var(--danger-fill)";
  if (minutes < COVER_MIN) return "var(--warn-fill)";
  return "var(--idle)";
}

function poly(points: Pt[]): string {
  return points.map((p) => `${p.sx},${p.sy}`).join(" ");
}

function taskLabel(t: Task): string {
  switch (t.kind) {
    case "fetch":
      return `fetch ${t.qty}`;
    case "move":
      return `move ${t.qty}`;
    case "reorder":
      return `reorder ${t.qty}`;
    case "check":
      return "check";
    case "rebalance":
      return "move empty";
  }
}

/* Pick a collision-free label anchor: candidates walk sideways from the
   arrow midpoint; the first clear spot wins, otherwise no label is drawn
   (one label per spot). */
function placeLabel(
  from: Pt,
  to: Pt,
  placed: Pt[],
  minDist = 6
): { at: Pt; offset: number } | null {
  const dx = to.sx - from.sx;
  const dy = to.sy - from.sy;
  const len = Math.hypot(dx, dy) || 1;
  const px = -dy / len;
  const py = dx / len;
  const mid = { sx: (from.sx + to.sx) / 2, sy: (from.sy + to.sy) / 2 };
  for (const offset of [2.5, -2.5, 5.5, -5.5, 8.5, -8.5]) {
    const at = { sx: mid.sx + px * offset, sy: mid.sy + py * offset };
    if (placed.every((p) => Math.hypot(p.sx - at.sx, p.sy - at.sy) >= minDist)) {
      placed.push(at);
      return { at, offset };
    }
  }
  return null;
}

export default function FloorMap({
  trolleys,
  cartons,
  alerts,
  tasks,
  racks,
  paused,
  nowMs,
  forecastByRack,
  selectedTrolleyId,
  highlightIds,
  extraRoute,
  onSelectTrolley,
  onSelectRack,
}: Props) {
  const levelStock = useMemo(() => {
    const stock = new Map<string, number>(); // "RACK-A:2" -> count
    for (const c of cartons) {
      if (c.missing || c.level === null) continue;
      if (!racks.some((r) => r.id === c.location)) continue;
      const k = `${c.location}:${c.level}`;
      stock.set(k, (stock.get(k) ?? 0) + 1);
    }
    return stock;
  }, [cartons, racks]);

  const rackById = useMemo(() => {
    const m = new Map<string, Rack>();
    for (const r of racks) m.set(r.id, r);
    return m;
  }, [racks]);

  const runoutRacks = useMemo(() => {
    const out = new Set<string>();
    for (const a of alerts) {
      if (a.kind === "runout" && rackById.has(a.location)) out.add(a.location);
    }
    return out;
  }, [alerts, rackById]);

  // Delay alerts: stalled trolley ring + label; late-task clock badge.
  const stalled = useMemo(() => {
    const out = new Map<string, number>();
    for (const a of alerts) {
      if (a.kind !== "delay") continue;
      const m = a.text.match(/^(T\d) /) ?? (a.location.startsWith("T") ? [a.location] : null);
      if (m) out.set(m[1], Math.max(0, nowMs / 1000 - a.ts));
    }
    return out;
  }, [alerts, nowMs]);

  const missingPoints = useMemo(() => {
    const out: { key: string; at: Pt }[] = [];
    for (const a of alerts) {
      if (a.kind !== "missing") continue;
      out.push({ key: a.id, at: resolvePoint(a.location) });
    }
    return out;
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [alerts, trolleys, rackById]);

  function resolvePoint(ref: string): Pt {
    const t = trolleys.find((t) => t.id === ref);
    if (t) return project(t.x, t.y, 1);
    const r = rackById.get(ref);
    if (r) return project(r.x, r.y, 1);
    return project(BOARD_W_CM / 2, BOARD_H_CM / 2, 1);
  }

  // One labelled arrow per open task; labels share the collision registry
  // with the missing-alert labels so nothing overlaps.
  const openTasks = tasks.filter((t) => t.status === "open" || t.status === "accepted");
  const labelPlacements = useMemo(() => {
    const placed: Pt[] = [];
    const out = new Map<string, { at: Pt; offset: number }>();
    for (const t of openTasks) {
      const spot = placeLabel(resolvePoint(t.src), resolvePoint(t.dst), placed);
      if (spot) out.set(t.id, spot);
    }
    return out;
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [openTasks, trolleys, rackById]);
  const missingLabels = useMemo(() => {
    const placed: Pt[] = [];
    const out = new Map<string, { start: Pt; at: Pt; offset: number }>();
    for (const seg of missingPoints) {
      const start = { sx: seg.at.sx - 9, sy: seg.at.sy - 9 };
      const spot = placeLabel(start, seg.at, placed);
      if (spot) out.set(seg.key, { start, ...spot });
    }
    return out;
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [missingPoints]);

  const boardCorners = poly([
    project(0, 0, 1),
    project(BOARD_W_CM, 0, 1),
    project(BOARD_W_CM, BOARD_H_CM, 1),
    project(0, BOARD_H_CM, 1),
  ]);

  return (
    <>
      <svg className="map-svg" viewBox={MAP_VIEWBOX} aria-label="Warehouse map">
        {/* board outline */}
        <polygon
          points={boardCorners}
          fill="var(--surface-sunk)"
          stroke="var(--border)"
          strokeWidth={0.5}
        />

        {/* racks at their live positions, with 3 level bars */}
        {racks.map((rack) => {
          const x0 = rack.x - RACK_HALF_W;
          const x1 = rack.x + RACK_HALF_W;
          const y0 = rack.y - RACK_HALF_D;
          const y1 = rack.y + RACK_HALF_D;
          const corners = poly([project(x0, y0, 1), project(x1, y0, 1), project(x1, y1, 1), project(x0, y1, 1)]);
          const frontTopLeft = project(x0, y1, 1);
          const frontTopRight = project(x1, y1, 1);
          const total = x1 - x0;
          const stock = [1, 2, 3].reduce((acc, lvl) => acc + (levelStock.get(`${rack.id}:${lvl}`) ?? 0), 0);
          const rate = forecastByRack[rack.id] ?? 0;
          const isRunout = runoutRacks.has(rack.id);
          const barH = 1.6;
          const gap = 0.4;
          const yTop = frontTopLeft.sy + 0.8;
          const namePos = project((x0 + x1) / 2, y0, 1);
          return (
            <g
              key={rack.id}
              role="button"
              tabIndex={0}
              aria-label={`${rack.id} rack, ${stock} cartons`}
              onClick={() => onSelectRack(rack.id)}
              onKeyDown={(e) => {
                if (e.key === "Enter" || e.key === " ") {
                  e.preventDefault();
                  onSelectRack(rack.id);
                }
              }}
              style={{ cursor: "pointer" }}
            >
              <title>{rack.id}</title>
              <polygon points={corners} fill="var(--rack)" stroke="var(--border)" strokeWidth={0.3} />
              <polygon
                points={`${frontTopLeft.sx},${frontTopLeft.sy} ${frontTopRight.sx},${frontTopRight.sy} ${frontTopRight.sx},${frontTopRight.sy + FACE_H} ${frontTopLeft.sx},${frontTopLeft.sy + FACE_H}`}
                fill="var(--rack)"
                stroke={isRunout ? "var(--danger)" : "var(--border)"}
                strokeWidth={isRunout ? 0.6 : 0.3}
                className={isRunout ? "pulse-once" : undefined}
              />
              {[3, 2, 1].map((lvl, i) => {
                const n = levelStock.get(`${rack.id}:${lvl}`) ?? 0;
                const by = yTop + i * (barH + gap);
                return (
                  <g key={lvl}>
                    <rect
                      x={frontTopLeft.sx + 1.2}
                      y={by}
                      width={total - 2.4}
                      height={barH}
                      rx={0.4}
                      fill={barFill(n, rate)}
                      stroke="var(--border)"
                      strokeWidth={0.2}
                    />
                    <text
                      x={frontTopRight.sx - 1.6}
                      y={by + barH - 0.15}
                      textAnchor="end"
                      fontSize={1.5}
                      fill="var(--ink-muted)"
                      style={{ pointerEvents: "none" }}
                    >
                      L{lvl}
                    </text>
                  </g>
                );
              })}
              <text
                x={namePos.sx}
                y={namePos.sy - 1.2}
                textAnchor="middle"
                fontSize={3}
                fontWeight={600}
                fill="var(--ink)"
              >
                {rack.id.replace("RACK-", "Rack ")}
              </text>
              {highlightIds.has(rack.id) && (
                <circle
                  cx={(frontTopLeft.sx + frontTopRight.sx) / 2}
                  cy={yTop + 2.5}
                  r={9}
                  fill="var(--primary-tint)"
                  opacity={0.85}
                />
              )}
            </g>
          );
        })}

        {/* task arrows: every open task draws a labelled arrow src -> dst */}
        {openTasks.map((t) => {
          const from = resolvePoint(t.src);
          const to = resolvePoint(t.dst);
          const spot = labelPlacements.get(t.id);
          return (
            <Route
              key={t.id}
              from={from}
              to={to}
              label={spot ? taskLabel(t) : undefined}
              labelOffset={spot?.offset}
            />
          );
        })}

        {/* missing cartons: solid red arrow onto the location, labelled */}
        {missingPoints.map((seg) => {
          const m = missingLabels.get(seg.key);
          return (
            <Route
              key={seg.key}
              from={m ? m.start : { sx: seg.at.sx - 9, sy: seg.at.sy - 9 }}
              to={seg.at}
              dashed={false}
              color="var(--danger)"
              label={m ? "missing" : undefined}
              labelOffset={m?.offset}
            />
          );
        })}

        {/* search route: dashed path from the board centre to the first result */}
        {extraRoute && <Route from={extraRoute.from} to={extraRoute.to} dashed />}

        {/* trolleys (top layer) */}
        {trolleys.map((t) => (
          <Trolley
            key={t.id}
            trolley={t}
            selected={selectedTrolleyId === t.id}
            highlighted={highlightIds.has(t.id)}
            stalledFor={stalled.get(t.id) ?? null}
            treatAsLastSeen={paused}
            nowMs={nowMs}
            onSelect={onSelectTrolley}
          />
        ))}
      </svg>

      <div className="map-legend" aria-hidden="true">
        <span className="legend-item">
          <MoveRight size={16} color="var(--moving)" /> Moving
        </span>
        <span className="legend-item">
          <Pause size={16} color="var(--idle)" /> Idle
        </span>
        <span className="legend-item">
          <EyeOff size={16} color="var(--warn)" /> Last seen
        </span>
        <span className="legend-item">
          <TriangleAlert size={16} color="var(--danger)" /> Problem
        </span>
      </div>
    </>
  );
}
