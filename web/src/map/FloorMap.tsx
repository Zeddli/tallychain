/* Isometric floor map (design 3.4). Layers bottom to top: floor, zones,
   racks with level bars, task arrows, missing segments, trolleys, highlights.
   The map is grey by default; colour appears only on things that need
   attention. Run-out zones get a steady red outline plus one pulse. */

import { useMemo } from "react";
import { EyeOff, MoveRight, Pause, TriangleAlert } from "lucide-react";
import type { Alert, Carton, Task, Trolley as TrolleyState, Zones } from "../types";
import Route, { type Pt } from "./Route";
import Trolley from "./Trolley";
import { MAP_VIEWBOX, RACKS, project } from "./projection";

interface Props {
  trolleys: TrolleyState[];
  cartons: Carton[];
  alerts: Alert[];
  tasks: Task[];
  zones: Zones;
  paused: boolean;
  nowMs: number;
  /* demand rate per zone (cartons/min) from the 1 Hz forecast; colours the
     rack level bars: --danger-fill below RUNOUT_ALERT_MIN, --warn-fill below
     COVER_MIN, --idle otherwise (design 3.4 layer 3) */
  forecastByZone: Record<string, number>;
  selectedTrolleyId: string | null;
  highlightIds: Set<string>;
  /* extra dashed route (e.g. STAGING → first search result), in projected pts */
  extraRoute?: { from: Pt; to: Pt } | null;
  onSelectTrolley: (id: string) => void;
  onSelectRack: (name: string) => void;
}

const BOARD_H = 75;
// mirror backend/app/config.py demo thresholds
const COVER_MIN = 30;
const RUNOUT_ALERT_MIN = 15;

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

export default function FloorMap({
  trolleys,
  cartons,
  alerts,
  tasks,
  zones,
  paused,
  nowMs,
  forecastByZone,
  selectedTrolleyId,
  highlightIds,
  extraRoute,
  onSelectTrolley,
  onSelectRack,
}: Props) {
  const levelStock = useMemo(() => {
    const stock = new Map<string, number>(); // "FORWARD:2" -> count
    for (const c of cartons) {
      if (c.missing || c.level === null) continue;
      if (!RACKS.some((r) => r.name === c.location)) continue;
      const k = `${c.location}:${c.level}`;
      stock.set(k, (stock.get(k) ?? 0) + 1);
    }
    return stock;
  }, [cartons]);

  const runoutZones = useMemo(() => {
    const out = new Set<string>();
    for (const a of alerts) {
      if (a.kind !== "runout") continue;
      const zone = zones[a.location] ? a.location : a.location.split("/")[0];
      if (zones[zone]) out.add(zone);
    }
    return out;
  }, [alerts, zones]);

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

  const missingSegments = useMemo(() => {
    const out: { key: string; from: string; to: string }[] = [];
    for (const a of alerts) {
      if (a.kind !== "missing") continue;
      const m = a.text.match(/between (\S+) and (\S+)/);
      if (m) out.push({ key: a.id, from: m[1], to: m[2] });
    }
    return out;
  }, [alerts]);

  function resolvePoint(ref: string): Pt {
    const t = trolleys.find((t) => t.id === ref);
    if (t) return project(t.x, t.y, 1);
    const zone = ref.split("/")[0];
    const r = zones[zone];
    if (r) return project((r[0] + r[1]) / 2, BOARD_H / 2, 1);
    return project(60, BOARD_H / 2, 1);
  }

  const openTasks = tasks.filter((t) => t.status === "open" || t.status === "accepted");

  return (
    <>
      <svg className="map-svg" viewBox={MAP_VIEWBOX} aria-label="Warehouse map">
        {/* zones */}
        {Object.entries(zones).map(([name, [x0, x1]]) => {
          const corners = poly([
            project(x0, 0, 1),
            project(x1, 0, 1),
            project(x1, BOARD_H, 1),
            project(x0, BOARD_H, 1),
          ]);
          const labelPos = project(x0 + 1, BOARD_H - 2, 1);
          const isRunout = runoutZones.has(name);
          return (
            <g key={name}>
              <polygon
                points={corners}
                fill="var(--zone-fill)"
                stroke={isRunout ? "var(--danger)" : "var(--border)"}
                strokeWidth={isRunout ? 0.6 : 0.3}
                className={isRunout ? "pulse-once" : undefined}
              />
              <text
                x={labelPos.sx}
                y={labelPos.sy + 2}
                fontSize={3}
                fontWeight={500}
                letterSpacing={0.12}
                fill="var(--zone-label)"
              >
                {name}
              </text>
            </g>
          );
        })}

        {/* racks with 3 level bars */}
        {RACKS.map((rack) => {
          const corners = poly([
            project(rack.x0, rack.y0, 1),
            project(rack.x1, rack.y0, 1),
            project(rack.x1, rack.y1, 1),
            project(rack.x0, rack.y1, 1),
          ]);
          const frontTopLeft = project(rack.x0, rack.y1, 1);
          const frontTopRight = project(rack.x1, rack.y1, 1);
          const faceH = 6;
          const total = rack.x1 - rack.x0;
          const stock = [1, 2, 3].reduce((acc, lvl) => acc + (levelStock.get(`${rack.name}:${lvl}`) ?? 0), 0);
          const rate = forecastByZone[rack.name] ?? 0;
          const barH = 1.5;
          const gap = 0.35;
          const y0 = frontTopLeft.sy + 0.7;
          return (
            <g
              key={rack.name}
              role="button"
              tabIndex={0}
              aria-label={`${rack.name} rack, ${stock} cartons`}
              onClick={() => onSelectRack(rack.name)}
              onKeyDown={(e) => {
                if (e.key === "Enter" || e.key === " ") {
                  e.preventDefault();
                  onSelectRack(rack.name);
                }
              }}
              style={{ cursor: "pointer" }}
            >
              <title>{`${rack.name} rack`}</title>
              <polygon points={corners} fill="var(--rack)" stroke="var(--border)" strokeWidth={0.3} />
              <polygon
                points={`${frontTopLeft.sx},${frontTopLeft.sy} ${frontTopRight.sx},${frontTopRight.sy} ${frontTopRight.sx},${frontTopRight.sy + faceH} ${frontTopLeft.sx},${frontTopLeft.sy + faceH}`}
                fill="var(--rack)"
                stroke="var(--border)"
                strokeWidth={0.3}
              />
              {[3, 2, 1].map((lvl, i) => {
                const n = levelStock.get(`${rack.name}:${lvl}`) ?? 0;
                const by = y0 + i * (barH + gap);
                return (
                  <g key={lvl}>
                    <rect
                      x={frontTopLeft.sx + 1}
                      y={by}
                      width={total - 2}
                      height={barH}
                      rx={0.4}
                      fill={barFill(n, rate)}
                      stroke="var(--border)"
                      strokeWidth={0.2}
                    />
                    <text
                      x={frontTopRight.sx + 1.5}
                      y={by + barH - 0.1}
                      fontSize={2.4}
                      fill="var(--zone-label)"
                    >
                      L{lvl}
                    </text>
                  </g>
                );
              })}
              {highlightIds.has(rack.name) && (
                <circle
                  cx={(frontTopLeft.sx + frontTopRight.sx) / 2}
                  cy={y0 + 2.5}
                  r={10}
                  fill="var(--primary-tint)"
                  opacity={0.85}
                />
              )}
            </g>
          );
        })}

        {/* task arrows: applied tasks draw dashed arrows from src to dst */}
        {openTasks.map((t) => (
          <Route
            key={t.id}
            from={resolvePoint(t.src)}
            to={resolvePoint(t.dst)}
            label={t.sku ? `${t.qty} × ${t.sku.split("-")[0]}` : undefined}
          />
        ))}

        {/* missing segments: solid red line between src and dst */}
        {missingSegments.map((seg) => {
          const from = resolvePoint(seg.from);
          const to = resolvePoint(seg.to);
          const mid = { sx: (from.sx + to.sx) / 2, sy: (from.sy + to.sy) / 2 };
          return (
            <g key={seg.key}>
              <line x1={from.sx} y1={from.sy} x2={to.sx} y2={to.sy} stroke="var(--danger)" strokeWidth={0.6} />
              <polygon
                points={`${mid.sx},${mid.sy - 1.6} ${mid.sx + 1.6},${mid.sy + 1.1} ${mid.sx - 1.6},${mid.sy + 1.1}`}
                fill="var(--danger)"
              />
            </g>
          );
        })}

        {/* search route: dashed path from STAGING to the first result */}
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
