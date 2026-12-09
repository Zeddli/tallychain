/* Real 3D warehouse view (replaces the 2D isometric SVG map). 1 unit = 1 cm;
   the board (120 x 75) is centred on the origin: scene X = board x - 60,
   scene Z = board y - 37.5, Y = up. The user can orbit, pan and zoom from
   any direction (OrbitControls); camera presets "3D" (default angled),
   "Top" (straight down) and "Reset" snap back.

   Layers: light floor with a subtle grid -> racks (4 posts, 3 shelf boards,
   SKU-tinted carton boxes, warn/danger level strips, floating labels) ->
   task arcs + missing marks on the floor -> trolleys (deck, wheels, handle,
   stacked cartons, floating status pill, stalled ring, ~300 ms position
   lerp). Click a trolley or rack to open its drawer. Colour tokens are
   mirrored as hex constants (three.js cannot read CSS variables). */

import { useEffect, useMemo, useRef, useState } from "react";
import { Canvas, useFrame, useThree, type ThreeEvent } from "@react-three/fiber";
import { Grid, Html, Line, OrbitControls } from "@react-three/drei";
import type { OrbitControls as OrbitControlsImpl } from "three-stdlib";
import * as THREE from "three";
import { fmtSeconds } from "../format";
import type {
  Alert,
  Carton,
  Rack,
  Task,
  Trolley as TrolleyState,
} from "../types";

/* ---- board / scale (mirrors backend/app/config.py + projection.ts) ---- */

const BOARD_W = 120;
const BOARD_H = 75;
function to3D(x: number, y: number): [number, number, number] {
  return [x - BOARD_W / 2, 0, y - BOARD_H / 2];
}

/* ---- colour tokens (web/src/styles/tokens.css as hex) ---- */

const C = {
  bg: "#f8fafc",
  floor: "#eef2f7",
  border: "#cbd5e1",
  gridCell: "#cbd5e1",
  gridSection: "#94a3b8",
  rack: "#94a3b8",
  post: "#64748b",
  primary: "#1d4ed8",
  primaryTint: "#eff6ff",
  danger: "#b91c1c",
  dangerFill: "#dc2626",
  warnFill: "#f59e0b",
  idle: "#64748b",
  sunk: "#f1f5f9",
  delay: "#c2410c",
  deck: "#475569",
  wheel: "#334155",
  handle: "#64748b",
};

/* fixed SKU palette (legend renders the same colours) */
const SKU_COLORS: Record<string, string> = {
  "MILO-24": "#8d6e63",
  "DETTOL-12": "#10b981",
  "MAGGI-30": "#f59e0b",
  "COKE-24": "#ef4444",
  "PAMPERS-4": "#3b82f6",
};
function skuColor(sku: string): string {
  return SKU_COLORS[sku] ?? "#94a3b8";
}

/* level strip colour: minutes of cover from the 1 Hz forecast (design 3.4) */
const COVER_MIN = 30;
const RUNOUT_ALERT_MIN = 15;
function stripColor(count: number, ratePerMin: number): string {
  if (count <= 0) return C.sunk;
  if (ratePerMin <= 0) return C.idle;
  const minutes = count / ratePerMin;
  if (minutes < RUNOUT_ALERT_MIN) return C.dangerFill;
  if (minutes < COVER_MIN) return C.warnFill;
  return C.idle;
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

/* ---- interaction helpers ---- */

function usePointerCursor() {
  const over = (e: ThreeEvent<MouseEvent>) => {
    e.stopPropagation();
    document.body.style.cursor = "pointer";
  };
  const out = () => {
    document.body.style.cursor = "auto";
  };
  return { over, out };
}

/* ---- camera rig: presets + orbit ---- */

type ViewName = "3d" | "top";
const VIEWS: Record<ViewName, { pos: [number, number, number] }> = {
  "3d": { pos: [0, 85, 95] },
  top: { pos: [0, 150, 0.01] },
};

function Rig({ view, reduced }: { view: { name: ViewName; n: number }; reduced: boolean }) {
  const ref = useRef<OrbitControlsImpl>(null);
  const camera = useThree((s) => s.camera);
  useEffect(() => {
    const pos = VIEWS[view.name].pos;
    camera.position.set(pos[0], pos[1], pos[2]);
    ref.current?.target.set(0, 0, 0);
    ref.current?.update();
  }, [view, camera]);
  return (
    <OrbitControls
      ref={ref}
      makeDefault
      enableDamping={!reduced}
      dampingFactor={0.08}
      maxPolarAngle={Math.PI / 2 - 0.05}
      minDistance={25}
      maxDistance={320}
    />
  );
}

/* ---- floor: the 120 x 75 board with a subtle grid ---- */

function Floor() {
  return (
    <group>
      {/* frame slightly larger than the board = the board outline */}
      <mesh receiveShadow rotation-x={-Math.PI / 2} position={[0, -0.06, 0]}>
        <planeGeometry args={[BOARD_W + 6, BOARD_H + 6]} />
        <meshStandardMaterial color={C.border} />
      </mesh>
      <mesh receiveShadow rotation-x={-Math.PI / 2}>
        <planeGeometry args={[BOARD_W, BOARD_H]} />
        <meshStandardMaterial color={C.floor} />
      </mesh>
      <Grid
        position={[0, 0.02, 0]}
        args={[BOARD_W, BOARD_H]}
        cellSize={10}
        cellThickness={0.6}
        cellColor={C.gridCell}
        sectionSize={30}
        sectionThickness={1}
        sectionColor={C.gridSection}
        fadeDistance={420}
        fadeStrength={1}
        infiniteGrid={false}
      />
    </group>
  );
}

/* ---- carton box (SKU tinted) ---- */

function CartonBox({
  position,
  color,
  size,
}: {
  position: [number, number, number];
  color: string;
  size: [number, number, number];
}) {
  return (
    <mesh position={position} castShadow>
      <boxGeometry args={size} />
      <meshStandardMaterial color={color} roughness={0.9} />
    </mesh>
  );
}

/* ---- warehouse rack: 4 posts, 3 shelves, cartons, level strips ---- */

const RACK_W = 26;
const RACK_D = 14;
const POST_H = 38;
const SHELF_YS = [6, 20, 34]; // level 1..3, bottom shelf lowest
const POSTS: [number, number][] = [
  [-RACK_W / 2, -RACK_D / 2],
  [RACK_W / 2, -RACK_D / 2],
  [-RACK_W / 2, RACK_D / 2],
  [RACK_W / 2, RACK_D / 2],
];

function Rack3D({
  rack,
  cartons,
  rate,
  runout,
  highlighted,
  onSelectRack,
}: {
  rack: Rack;
  cartons: Carton[];
  rate: number;
  runout: boolean;
  highlighted: boolean;
  onSelectRack: (id: string) => void;
}) {
  const { over, out } = usePointerCursor();
  const [px, , pz] = to3D(rack.x, rack.y);
  const byLevel = useMemo(() => {
    const m = new Map<number, Carton[]>();
    for (const c of cartons) {
      if (c.missing || c.location !== rack.id) continue;
      const lvl = c.level ?? 1;
      const list = m.get(lvl);
      if (list) list.push(c);
      else m.set(lvl, [c]);
    }
    return m;
  }, [cartons, rack.id]);
  const total = [1, 2, 3].reduce((acc, lvl) => acc + (byLevel.get(lvl)?.length ?? 0), 0);

  return (
    <group
      position={[px, 0, pz]}
      onClick={(e) => {
        e.stopPropagation();
        onSelectRack(rack.id);
      }}
      onPointerOver={over}
      onPointerOut={out}
    >
      {/* transparent hit volume so clicks never fall between the meshes */}
      <mesh position={[0, POST_H / 2, 0]}>
        <boxGeometry args={[RACK_W + 2, POST_H, RACK_D + 2]} />
        <meshBasicMaterial transparent opacity={0} depthWrite={false} />
      </mesh>
      {POSTS.map(([x, z], i) => (
        <mesh key={i} position={[x, POST_H / 2, z]} castShadow>
          <boxGeometry args={[1.2, POST_H, 1.2]} />
          <meshStandardMaterial color={C.post} />
        </mesh>
      ))}
      {[1, 2, 3].map((lvl) => {
        const y = SHELF_YS[lvl - 1];
        const list = byLevel.get(lvl) ?? [];
        return (
          <group key={lvl}>
            <mesh position={[0, y, 0]} castShadow receiveShadow>
              <boxGeometry args={[RACK_W, 1.2, RACK_D]} />
              <meshStandardMaterial color={C.rack} />
            </mesh>
            {/* warn/danger level bar as a thin strip on the shelf's front edge */}
            <mesh position={[0, y + 1, RACK_D / 2 + 0.3]}>
              <boxGeometry args={[RACK_W, 1.4, 0.8]} />
              <meshStandardMaterial color={stripColor(list.length, rate)} />
            </mesh>
            {list.map((c, i) => (
              <CartonBox
                key={c.marker_id}
                position={[(i - (list.length - 1) / 2) * 11.5, y + 4.7, 0]}
                color={skuColor(c.sku)}
                size={[10, 7, 9]}
              />
            ))}
          </group>
        );
      })}
      {highlighted && (
        <mesh rotation-x={-Math.PI / 2} position={[0, 0.04, 0]}>
          <circleGeometry args={[17, 40]} />
          <meshBasicMaterial color={C.primaryTint} transparent opacity={0.9} />
        </mesh>
      )}
      {runout && (
        <mesh rotation-x={-Math.PI / 2} position={[0, 0.05, 0]}>
          <ringGeometry args={[17.4, 18.2, 48]} />
          <meshBasicMaterial color={C.danger} />
        </mesh>
      )}
      <Html position={[0, POST_H + 5, 0]} center>
        <div className="map3d-label">
          {rack.id.replace("RACK-", "Rack ")} · {total}
        </div>
      </Html>
    </group>
  );
}

/* ---- platform trolley: deck, 4 wheels, push handle, carton stack ---- */

function Trolley3D({
  trolley,
  cartons,
  stalledFor,
  treatAsLastSeen,
  nowMs,
  selected,
  highlighted,
  reduced,
  onSelectTrolley,
}: {
  trolley: TrolleyState;
  cartons: Carton[];
  stalledFor: number | null;
  treatAsLastSeen: boolean;
  nowMs: number;
  selected: boolean;
  highlighted: boolean;
  reduced: boolean;
  onSelectTrolley: (id: string) => void;
}) {
  const { over, out } = usePointerCursor();
  const group = useRef<THREE.Group>(null);
  const target = useRef(new THREE.Vector3());
  const [tx, , tz] = to3D(trolley.x, trolley.y);
  useEffect(() => {
    target.current.set(tx, 0, tz);
    // snap on mount, lerp afterwards
    group.current?.position.set(tx, 0, tz);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
  useEffect(() => {
    target.current.set(tx, 0, tz);
  }, [tx, tz]);
  useFrame((_, delta) => {
    const g = group.current;
    if (!g) return;
    if (reduced) {
      g.position.copy(target.current);
      return;
    }
    g.position.lerp(target.current, Math.min(1, delta / 0.3));
  });

  const onTrolley = cartons.filter((c) => !c.missing && c.location === trolley.id);
  const nowSec = nowMs / 1000;
  const status = treatAsLastSeen ? "last_seen" : trolley.status;
  const idleSec = Math.max(0, nowSec - trolley.moved_ts);
  const unseenSec = Math.max(0, nowSec - trolley.last_seen_ts);
  const chipClass =
    status === "moving" ? "chip chip-moving" : status === "idle" ? "chip chip-idle" : "chip chip-last_seen";
  let pill =
    status === "idle"
      ? `Idle ${fmtSeconds(idleSec)}`
      : status === "last_seen"
        ? `Last seen ${fmtSeconds(unseenSec)} ago`
        : "Moving";
  let pillStyle: Record<string, string> | undefined;
  if (stalledFor !== null) {
    pill = `Stalled ${fmtSeconds(stalledFor)}`;
    pillStyle = { background: "#fff7ed", color: C.delay };
  }

  return (
    <group
      ref={group}
      onClick={(e) => {
        e.stopPropagation();
        onSelectTrolley(trolley.id);
      }}
      onPointerOver={over}
      onPointerOut={out}
    >
      <mesh position={[0, 7, 0]}>
        <boxGeometry args={[18, 14, 14]} />
        <meshBasicMaterial transparent opacity={0} depthWrite={false} />
      </mesh>
      {highlighted && (
        <mesh rotation-x={-Math.PI / 2} position={[0, 0.04, 0]}>
          <circleGeometry args={[12, 40]} />
          <meshBasicMaterial color={C.primaryTint} transparent opacity={0.9} />
        </mesh>
      )}
      {selected && (
        <mesh rotation-x={-Math.PI / 2} position={[0, 0.05, 0]}>
          <ringGeometry args={[11.6, 12.4, 40]} />
          <meshBasicMaterial color={C.primary} />
        </mesh>
      )}
      {stalledFor !== null && (
        /* orange ring on the floor under a stalled trolley */
        <mesh rotation-x={-Math.PI / 2} position={[0, 0.06, 0]}>
          <ringGeometry args={[10.4, 11.4, 40]} />
          <meshBasicMaterial color={C.delay} />
        </mesh>
      )}
      {/* deck */}
      <mesh position={[0, 3.8, 0]} castShadow>
        <boxGeometry args={[16, 1.2, 12]} />
        <meshStandardMaterial color={C.deck} />
      </mesh>
      {/* 4 wheels */}
      {[
        [-6, -4],
        [6, -4],
        [-6, 4],
        [6, 4],
      ].map(([x, z], i) => (
        <mesh key={i} position={[x, 1.6, z]} rotation-z={Math.PI / 2} castShadow>
          <cylinderGeometry args={[1.6, 1.6, 1.2, 16]} />
          <meshStandardMaterial color={C.wheel} />
        </mesh>
      ))}
      {/* push handle at the back */}
      {[-7, 7].map((x) => (
        <mesh key={x} position={[x, 8.9, -5.6]}>
          <cylinderGeometry args={[0.4, 0.4, 9, 8]} />
          <meshStandardMaterial color={C.handle} />
        </mesh>
      ))}
      <mesh position={[0, 13.5, -5.6]} castShadow>
        <boxGeometry args={[14.8, 0.8, 0.8]} />
        <meshStandardMaterial color={C.handle} />
      </mesh>
      {/* one box per carton on the trolley, stacked on the deck */}
      {onTrolley.map((c, i) => {
        const col = i % 2 === 0 ? -3.9 : 3.9;
        const row = Math.floor(i / 2) % 2 === 0 ? -2.8 : 2.8;
        const layer = Math.floor(i / 4);
        return (
          <CartonBox
            key={c.marker_id}
            position={[col, 7.9 + layer * 7, row]}
            color={skuColor(c.sku)}
            size={[7, 6.5, 5.4]}
          />
        );
      })}
      <Html position={[0, 19, 0]} center>
        <div className="map3d-tag">
          <strong>{trolley.id}</strong>
          <span className={chipClass} style={pillStyle}>
            {pill}
          </span>
        </div>
      </Html>
    </group>
  );
}

/* ---- floor arcs: task arrows and missing marks ---- */

function arcPoints(from: { x: number; y: number }, to: { x: number; y: number }): THREE.Vector3[] {
  const a = new THREE.Vector3(...to3D(from.x, from.y)).setY(0.3);
  const b = new THREE.Vector3(...to3D(to.x, to.y)).setY(0.3);
  const dir = b.clone().sub(a);
  const len = dir.length() || 1;
  const perp = new THREE.Vector3(-dir.z, 0, dir.x).normalize().multiplyScalar(Math.min(12, len * 0.15));
  const mid = a.clone().add(b).multiplyScalar(0.5).add(perp).setY(0.3);
  return new THREE.QuadraticBezierCurve3(a, mid, b).getPoints(40);
}

function TaskArc({
  task,
  from,
  to,
}: {
  task: Task;
  from: { x: number; y: number };
  to: { x: number; y: number };
}) {
  const points = useMemo(() => arcPoints(from, to), [from.x, from.y, to.x, to.y]);
  return (
    <>
      <Line points={points} color={C.primary} lineWidth={2.5} dashed dashSize={2.5} gapSize={1.8} />
      <Html position={points[Math.floor(points.length / 2)]} center>
        <div className="map3d-task-label">{taskLabel(task)}</div>
      </Html>
    </>
  );
}

function MissingMark({ at }: { at: { x: number; y: number } }) {
  const points = useMemo(() => {
    const end = new THREE.Vector3(...to3D(at.x, at.y)).setY(0.4);
    const startX = Math.max(0, Math.min(BOARD_W, at.x - 14));
    const startY = Math.max(0, Math.min(BOARD_H, at.y - 14));
    const start = new THREE.Vector3(...to3D(startX, startY)).setY(0.4);
    return [start, end];
  }, [at.x, at.y]);
  const mid = points[0].clone().add(points[1]).multiplyScalar(0.5);
  return (
    <>
      <Line points={points} color={C.danger} lineWidth={3} />
      <Html position={mid} center>
        <div className="map3d-missing-label">missing</div>
      </Html>
    </>
  );
}

/* ---- component ---- */

interface Props {
  trolleys: TrolleyState[];
  cartons: Carton[];
  alerts: Alert[];
  tasks: Task[];
  racks: Rack[];
  paused: boolean;
  nowMs: number;
  forecastByRack: Record<string, number>;
  selectedTrolleyId: string | null;
  highlightIds: Set<string>;
  /* dashed search route (board centre -> first search result), board cm */
  extraRoute?: { from: { x: number; y: number }; to: { x: number; y: number } } | null;
  onSelectTrolley: (id: string) => void;
  onSelectRack: (id: string) => void;
}

export default function Map3D({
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
  const [view, setView] = useState<{ name: ViewName; n: number }>({ name: "3d", n: 0 });
  const reduced = useMemo(
    () => window.matchMedia("(prefers-reduced-motion: reduce)").matches,
    []
  );
  const rackById = useMemo(() => {
    const m = new Map<string, Rack>();
    for (const r of racks) m.set(r.id, r);
    return m;
  }, [racks]);

  // delay alerts: stalled trolley ring + "Stalled Ns" pill
  const stalled = useMemo(() => {
    const out = new Map<string, number>();
    for (const a of alerts) {
      if (a.kind !== "delay") continue;
      const m = a.text.match(/^(T\d) /);
      const tid = m ? m[1] : a.location.startsWith("T") ? a.location : null;
      if (tid) out.set(tid, Math.max(0, nowMs / 1000 - a.ts));
    }
    return out;
  }, [alerts, nowMs]);

  // one mark per alert id: never render the same missing alert twice
  const missingAlerts = useMemo(() => {
    const out: Alert[] = [];
    const seen = new Set<string>();
    for (const a of alerts) {
      if (a.kind !== "missing" || seen.has(a.id)) continue;
      seen.add(a.id);
      out.push(a);
    }
    return out;
  }, [alerts]);

  const openTasks = useMemo(
    () => tasks.filter((t) => t.status === "open" || t.status === "accepted"),
    [tasks]
  );

  const skus = useMemo(() => [...new Set(cartons.map((c) => c.sku))].sort(), [cartons]);

  function boardPoint(ref: string): { x: number; y: number } {
    const t = trolleys.find((t) => t.id === ref);
    if (t) return { x: t.x, y: t.y };
    const r = rackById.get(ref);
    if (r) return { x: r.x, y: r.y };
    return { x: BOARD_W / 2, y: BOARD_H / 2 };
  }

  function setPreset(name: ViewName) {
    setView((v) => ({ name, n: v.n + 1 }));
  }

  return (
    <div className="map3d">
      <Canvas shadows dpr={[1, 2]} camera={{ position: VIEWS["3d"].pos, fov: 45, near: 1, far: 800 }}>
        <color attach="background" args={[C.bg]} />
        <ambientLight intensity={0.85} />
        <directionalLight
          position={[70, 110, 60]}
          intensity={1.3}
          castShadow
          shadow-mapSize-width={2048}
          shadow-mapSize-height={2048}
          shadow-camera-left={-90}
          shadow-camera-right={90}
          shadow-camera-top={90}
          shadow-camera-bottom={-90}
          shadow-camera-near={20}
          shadow-camera-far={300}
          shadow-bias={-0.0005}
        />
        <Rig view={view} reduced={reduced} />
        <Floor />
        {racks.map((r) => (
          <Rack3D
            key={r.id}
            rack={r}
            cartons={cartons}
            rate={forecastByRack[r.id] ?? 0}
            runout={alerts.some((a) => a.kind === "runout" && a.location === r.id)}
            highlighted={highlightIds.has(r.id)}
            onSelectRack={onSelectRack}
          />
        ))}
        {openTasks.map((t) => (
          <TaskArc key={t.id} task={t} from={boardPoint(t.src)} to={boardPoint(t.dst)} />
        ))}
        {extraRoute && (
          <Line
            points={[
              new THREE.Vector3(...to3D(extraRoute.from.x, extraRoute.from.y)).setY(0.3),
              new THREE.Vector3(...to3D(extraRoute.to.x, extraRoute.to.y)).setY(0.3),
            ]}
            color={C.primary}
            lineWidth={2}
            dashed
            dashSize={2.5}
            gapSize={1.8}
          />
        )}
        {missingAlerts.map((a) => (
          <MissingMark key={a.id} at={boardPoint(a.location)} />
        ))}
        {trolleys.map((t) => (
          <Trolley3D
            key={t.id}
            trolley={t}
            cartons={cartons}
            stalledFor={stalled.get(t.id) ?? null}
            treatAsLastSeen={paused}
            nowMs={nowMs}
            selected={selectedTrolleyId === t.id}
            highlighted={highlightIds.has(t.id)}
            reduced={reduced}
            onSelectTrolley={onSelectTrolley}
          />
        ))}
      </Canvas>

      <div className="map3d-controls" role="group" aria-label="Camera presets">
        <button
          type="button"
          className={view.name === "3d" ? "active" : undefined}
          onClick={() => setPreset("3d")}
        >
          3D
        </button>
        <button
          type="button"
          className={view.name === "top" ? "active" : undefined}
          onClick={() => setPreset("top")}
        >
          Top
        </button>
        <button type="button" onClick={() => setPreset("3d")}>
          Reset
        </button>
      </div>

      <div className="map-legend" aria-hidden="true">
        {skus.map((sku) => (
          <span className="legend-item" key={sku}>
            <span className="map3d-swatch" style={{ background: skuColor(sku) }} />
            {sku}
          </span>
        ))}
        <span className="legend-item">
          <span className="map3d-swatch" style={{ background: C.dangerFill }} /> Problem
        </span>
      </div>
    </div>
  );
}
