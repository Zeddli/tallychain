/* Real 3D warehouse view styled after docs/design/reference-floorplan.png:
   neutral greyscale models with kraft cardboard cartons, colour reserved
   for exceptions (orange = stalled/low, red = runout/missing). 1 unit = 1 cm;
   the floor plan (from /state "floor": overhead frame / marker scale,
   fallback 120 x 75) is centred on the origin: scene X = floor x - w/2,
   scene Z = floor y - h/2, Y = up. Camera presets "3D" (default angled),
   "Top" (straight down) and "Reset" snap back.

   Layers: light floor with a subtle grid -> racks (dark metal uprights with
   hole marks, cross bracing, one shelf deck per level with front beams, 5
   slots per level divided by panels, kraft cartons with tape + SKU label
   patches) -> task arcs + missing marks on the floor -> trolleys (rimmed
   deck, lower shelf, 4 swivel casters, tubular handle, carton stack; wheels
   spin and a dust trail follows while moving, orange outline box when
   stalled, greyed out when last seen). Racks are drawn at the position and
   footprint calibrated in /setup. Callouts are leader lines to uppercase
   side tags (e.g. "LOW STOCK · RACK A", "STALLED · T2") instead of text
   above objects. Repeated parts render through drei <Instances> so the
   scene stays smooth. Colour tokens are mirrored as hex constants (three.js
   cannot read CSS variables). */

import { useEffect, useMemo, useRef, useState } from "react";
import { Canvas, useFrame, useThree, type ThreeEvent } from "@react-three/fiber";
import { Grid, Html, Instance, Instances, Line, OrbitControls } from "@react-three/drei";
import type { OrbitControls as OrbitControlsImpl } from "three-stdlib";
import * as THREE from "three";
import { fmtSeconds } from "../format";
import type {
  Alert,
  Carton,
  FloorSize,
  Rack,
  Task,
  Trolley as TrolleyState,
} from "../types";

/* ---- floor / scale (from /state "floor"; mirrors backend/app/config.py) ---- */

const FALLBACK_FLOOR: FloorSize = { w: 120, h: 75 };
type Board = FloorSize;
function to3D(board: Board, x: number, y: number): [number, number, number] {
  return [x - board.w / 2, 0, y - board.h / 2];
}
type Vec3 = [number, number, number];

/* ---- colour tokens (web/src/styles/tokens.css as hex) ---- */

const C = {
  bg: "#f8fafc",
  floor: "#eef2f7",
  border: "#cbd5e1",
  gridCell: "#cbd5e1",
  gridSection: "#94a3b8",
  post: "#475569",
  brace: "#3f4c5e",
  shelf: "#64748b",
  primary: "#1d4ed8",
  primaryTint: "#eff6ff",
  danger: "#b91c1c",
  dangerFill: "#dc2626",
  warnFill: "#f59e0b",
  idle: "#64748b",
  sunk: "#f1f5f9",
  delay: "#c2410c",
  deck: "#5a6678",
  rim: "#475569",
  wheel: "#2e3743",
  handle: "#6b7686",
  caster: "#3b4754",
  kraft: "#c8a273",
  tape: "#8a6a46",
};

/* fixed SKU palette (legend renders the same colours) */
const SKU_COLORS: Record<string, string> = {
  "MILO-24": "#8d6e63",
  "NESCAFE-12": "#10b981",
  "MAGGI-30": "#f59e0b",
  "DUTCHLADY-6": "#ef4444",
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
  "3d": { pos: [0, 120, 150] },
  top: { pos: [0, 200, 0.01] },
};

function Rig({ view, reduced }: { view: { name: ViewName; n: number }; reduced: boolean }) {
  const ref = useRef<OrbitControlsImpl>(null);
  const camera = useThree((s) => s.camera);
  useEffect(() => {
    const pos = VIEWS[view.name].pos;
    camera.position.set(pos[0], pos[1], pos[2]);
    ref.current?.target.set(0, 12, 0);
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

/* ---- floor: the calibrated floor plan with a subtle grid ---- */

function Floor({ board }: { board: Board }) {
  return (
    <group>
      {/* frame slightly larger than the floor = the floor outline */}
      <mesh receiveShadow rotation-x={-Math.PI / 2} position={[0, -0.06, 0]}>
        <planeGeometry args={[board.w + 6, board.h + 6]} />
        <meshStandardMaterial color={C.border} />
      </mesh>
      <mesh receiveShadow rotation-x={-Math.PI / 2}>
        <planeGeometry args={[board.w, board.h]} />
        <meshStandardMaterial color={C.floor} />
      </mesh>
      <Grid
        position={[0, 0.02, 0]}
        args={[board.w, board.h]}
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

/* ---- cardboard carton: kraft body, tape strip over the top and down the
   front, SKU colour label patch on the front face. Rendered through three
   <Instances> (bodies / tape / labels) for one draw call per part. ---- */

interface CartonSpec {
  pos: Vec3;
  size: Vec3;
  sku: string;
}

function CartonSet({ items, ghost = false }: { items: CartonSpec[]; ghost?: boolean }) {
  if (items.length === 0) return null;
  const body = ghost ? "#9ca3af" : C.kraft;
  const tape = ghost ? "#9ca3af" : C.tape;
  return (
    <>
      <Instances key={`b${items.length}`} limit={items.length} castShadow>
        <boxGeometry />
        <meshStandardMaterial color={body} roughness={0.92} transparent={ghost} opacity={ghost ? 0.45 : 1} />
        {items.map((b, i) => (
          <Instance key={i} position={b.pos} scale={b.size} />
        ))}
      </Instances>
      {/* tape: one strip across the top, one running down the front face */}
      <Instances key={`t${items.length}`} limit={items.length * 2} castShadow>
        <boxGeometry />
        <meshStandardMaterial color={tape} roughness={0.85} transparent={ghost} opacity={ghost ? 0.45 : 1} />
        {items.flatMap((b, i) => {
          const [x, y, z] = b.pos;
          const [w, h, d] = b.size;
          const top = y + h / 2;
          return [
            <Instance key={`t${i}`} position={[x, top + 0.04, z]} scale={[w * 0.3, 0.35, d + 0.25]} />,
            <Instance key={`f${i}`} position={[x, top - h * 0.15, z + d / 2 + 0.05]} scale={[w * 0.3, h * 0.3, 0.25]} />,
          ];
        })}
      </Instances>
      {/* SKU label patch: white base material tinted per instance */}
      <Instances key={`l${items.length}`} limit={items.length}>
        <boxGeometry />
        <meshStandardMaterial color={ghost ? "#9ca3af" : "#ffffff"} roughness={0.6} transparent={ghost} opacity={ghost ? 0.45 : 1} />
        {items.map((b, i) => {
          const [x, y, z] = b.pos;
          const [w, h, d] = b.size;
          return (
            <Instance
              key={i}
              color={ghost ? "#ffffff" : skuColor(b.sku)}
              position={[x, y - h * 0.12, z + d / 2 + 0.05]}
              scale={[w * 0.62, h * 0.26, 0.25]}
            />
          );
        })}
      </Instances>
    </>
  );
}

/* ---- warehouse racking: dark perforated uprights, cross bracing, one shelf
   deck per level with front stock beams, 5 visible slots per level. One
   shared set of instanced meshes for every rack. Racks sit at their
   calibrated position with their calibrated footprint (fallback 30 x 14). ---- */

const RACK_W_FALLBACK = 30;
const RACK_D_FALLBACK = 14;
const POST_H = 52;
const SHELF_YS = [6, 19, 32, 45]; // level 1..4, bottom shelf lowest
const SLOTS = 2; // two cartons per shelf level
const CART = { W: 5, H: 8, D: 10 }; // carton in a slot
const HOLE_YS = [9, 20, 31, 42, 51]; // perforation marks along the uprights

interface PartSpec {
  p: Vec3;
  r?: Vec3;
  s: Vec3;
}

function RackStruct({
  racks,
  cartons,
  forecastByRack,
  board,
}: {
  racks: Rack[];
  cartons: Carton[];
  forecastByRack: Record<string, number>;
  board: Board;
}) {
  const specs = useMemo(() => {
    const posts: PartSpec[] = [];
    const holes: PartSpec[] = [];
    const tops: PartSpec[] = [];
    const braces: PartSpec[] = [];
    const decks: PartSpec[] = [];
    const beams: { spec: PartSpec; color: string }[] = [];
    const dividers: PartSpec[] = [];
    const bodies: CartonSpec[] = [];
    for (const rack of racks) {
      const [px, , pz] = to3D(board, rack.x, rack.y);
      const rate = forecastByRack[rack.id] ?? 0;
      const RACK_W = rack.w ?? RACK_W_FALLBACK;
      const RACK_D = rack.h ?? RACK_D_FALLBACK;
      const SLOT_W = (RACK_W - 2) / SLOTS; // inner width minus the two end panels
      const ANG_BACK = Math.atan(RACK_W / POST_H); // back-face X brace tilt
      const L_BACK = Math.hypot(RACK_W, POST_H);
      const ANG_SIDE = Math.atan(RACK_D / POST_H); // side-face X brace tilt
      const L_SIDE = Math.hypot(RACK_D, POST_H);
      // 4 uprights with perforation marks
      for (const [ox, oz] of [
        [-1, -1],
        [1, -1],
        [-1, 1],
        [1, 1],
      ] as const) {
        const x = px + ox * (RACK_W / 2 - 0.55);
        const z = pz + oz * (RACK_D / 2 - 0.55);
        posts.push({ p: [x, POST_H / 2, z], s: [1.1, POST_H, 1.1] });
        for (const hy of HOLE_YS) holes.push({ p: [x, hy, z], s: [1.45, 0.9, 1.45] });
      }
      // top ties between the uprights
      for (const oz of [-1, 1]) {
        tops.push({ p: [px, POST_H - 0.6, pz + oz * (RACK_D / 2 - 0.6)], s: [RACK_W - 1, 1.1, 1.2] });
      }
      // cross bracing: X on the back face and on both side faces
      braces.push(
        { p: [px, POST_H / 2, pz - RACK_D / 2 + 0.25], r: [0, 0, ANG_BACK], s: [0.7, L_BACK, 0.7] },
        { p: [px, POST_H / 2, pz - RACK_D / 2 + 0.25], r: [0, 0, -ANG_BACK], s: [0.7, L_BACK, 0.7] },
        { p: [px - RACK_W / 2 + 0.25, POST_H / 2, pz], r: [ANG_SIDE, 0, 0], s: [0.7, L_SIDE, 0.7] },
        { p: [px - RACK_W / 2 + 0.25, POST_H / 2, pz], r: [-ANG_SIDE, 0, 0], s: [0.7, L_SIDE, 0.7] },
        { p: [px + RACK_W / 2 - 0.25, POST_H / 2, pz], r: [ANG_SIDE, 0, 0], s: [0.7, L_SIDE, 0.7] },
        { p: [px + RACK_W / 2 - 0.25, POST_H / 2, pz], r: [-ANG_SIDE, 0, 0], s: [0.7, L_SIDE, 0.7] },
      );
      // group this rack's cartons per level
      const byLevel = new Map<number, Carton[]>();
      for (const c of cartons) {
        if (c.missing || c.location !== rack.id) continue;
        const lvl = c.level ?? 1;
        const list = byLevel.get(lvl);
        if (list) list.push(c);
        else byLevel.set(lvl, [c]);
      }
      for (let lvl = 1; lvl <= SHELF_YS.length; lvl++) {
        const y = SHELF_YS[lvl - 1];
        decks.push({ p: [px, y, pz], s: [RACK_W, 1.2, RACK_D] });
        const list = (byLevel.get(lvl) ?? [])
          .sort((a, b) => a.marker_id - b.marker_id)
          .slice(0, SLOTS);
        // front beam carries the stock level colour (grey unless warn/danger)
        beams.push({
          spec: { p: [px, y - 1.5, pz + RACK_D / 2 + 0.2], s: [RACK_W, 1.8, 0.8] },
          color: stripColor(list.length, rate),
        });
        list.forEach((c, i) => {
          const x = px - RACK_W / 2 + 1 + SLOT_W * (i + 0.5);
          bodies.push({ pos: [x, y + 4.6, pz], size: [CART.W, CART.H, CART.D], sku: c.sku });
        });
      }
    }
    return { posts, holes, tops, braces, decks, beams, dividers, bodies };
  }, [racks, cartons, forecastByRack]);

  return (
    <>
      <Instances limit={specs.posts.length} castShadow>
        <boxGeometry />
        <meshStandardMaterial color={C.post} roughness={0.6} />
        {specs.posts.map((s, i) => (
          <Instance key={i} position={s.p} scale={s.s} />
        ))}
      </Instances>
      {/* darker bands crossing the uprights read as perforation holes */}
      <Instances limit={specs.holes.length}>
        <boxGeometry />
        <meshStandardMaterial color={C.brace} roughness={0.7} />
        {specs.holes.map((s, i) => (
          <Instance key={i} position={s.p} scale={s.s} />
        ))}
      </Instances>
      <Instances limit={specs.tops.length} castShadow>
        <boxGeometry />
        <meshStandardMaterial color={C.post} roughness={0.6} />
        {specs.tops.map((s, i) => (
          <Instance key={i} position={s.p} scale={s.s} />
        ))}
      </Instances>
      <Instances limit={specs.braces.length} castShadow>
        <boxGeometry />
        <meshStandardMaterial color={C.brace} roughness={0.65} />
        {specs.braces.map((s, i) => (
          <Instance key={i} position={s.p} rotation={s.r ?? [0, 0, 0]} scale={s.s} />
        ))}
      </Instances>
      <Instances limit={specs.decks.length} castShadow>
        <boxGeometry />
        <meshStandardMaterial color={C.shelf} roughness={0.7} />
        {specs.decks.map((s, i) => (
          <Instance key={i} position={s.p} scale={s.s} />
        ))}
      </Instances>
      <Instances limit={specs.dividers.length}>
        <boxGeometry />
        <meshStandardMaterial color={C.shelf} roughness={0.7} />
        {specs.dividers.map((s, i) => (
          <Instance key={i} position={s.p} scale={s.s} />
        ))}
      </Instances>
      {/* stock beams: white base tinted per instance so warn/danger pop */}
      <Instances limit={specs.beams.length} castShadow>
        <boxGeometry />
        <meshStandardMaterial color="#ffffff" roughness={0.7} />
        {specs.beams.map((b, i) => (
          <Instance key={i} position={b.spec.p} scale={b.spec.s} color={b.color} />
        ))}
      </Instances>
      <CartonSet items={specs.bodies} />
    </>
  );
}

/* invisible click volume + floor highlights + leader-line callout per rack */

type CalloutTone = "info" | "warn" | "danger";
const CALLOUT_COLOR: Record<CalloutTone, string> = {
  info: C.idle,
  warn: C.delay,
  danger: C.danger,
};

function Callout({ anchor, side, text, tone }: { anchor: Vec3; side: Vec3; text: string; tone: CalloutTone }) {
  const col = CALLOUT_COLOR[tone];
  return (
    <>
      <mesh position={anchor}>
        <sphereGeometry args={[0.6, 8, 8]} />
        <meshBasicMaterial color={col} />
      </mesh>
      <Line points={[anchor, side]} color={col} lineWidth={1.5} />
      <Html position={side} center>
        <div className={`map3d-callout ${tone}`}>{text}</div>
      </Html>
    </>
  );
}

function RackHit({
  rack,
  cartons,
  rate,
  runout,
  highlighted,
  board,
  onSelectRack,
}: {
  rack: Rack;
  cartons: Carton[];
  rate: number;
  runout: boolean;
  highlighted: boolean;
  board: Board;
  onSelectRack: (id: string) => void;
}) {
  const { over, out } = usePointerCursor();
  const [px, , pz] = to3D(board, rack.x, rack.y);
  const rackW = rack.w ?? RACK_W_FALLBACK;
  const rackD = rack.h ?? RACK_D_FALLBACK;
  const total = useMemo(
    () => cartons.filter((c) => !c.missing && c.location === rack.id).length,
    [cartons, rack.id]
  );
  const minutes = rate > 0 && total > 0 ? total / rate : Infinity;
  const tone: CalloutTone = runout ? "danger" : minutes < COVER_MIN ? "warn" : "info";
  const name = rack.id.replace("RACK-", "Rack ");
  const text =
    tone === "danger"
      ? `RUNOUT · ${name} · ${total}`
      : tone === "warn"
        ? `LOW STOCK · ${name} · ${total}`
        : `${name} · ${total}`;
  const dir = px >= 0 ? 1 : -1;
  const anchor: Vec3 = [px, POST_H + 7, pz];
  const side: Vec3 = [px + dir * 32, POST_H + 7, pz];

  return (
    <>
      {/* transparent hit volume so clicks never fall between the meshes */}
      <mesh
        position={[px, POST_H / 2, pz]}
        onClick={(e) => {
          e.stopPropagation();
          onSelectRack(rack.id);
        }}
        onPointerOver={over}
        onPointerOut={out}
      >
        <boxGeometry args={[rackW + 2, POST_H, rackD + 2]} />
        <meshBasicMaterial transparent opacity={0} depthWrite={false} />
      </mesh>
      {highlighted && (
        <mesh rotation-x={-Math.PI / 2} position={[px, 0.04, pz]}>
          <circleGeometry args={[19, 40]} />
          <meshBasicMaterial color={C.primaryTint} transparent opacity={0.9} />
        </mesh>
      )}
      {runout && (
        <mesh rotation-x={-Math.PI / 2} position={[px, 0.05, pz]}>
          <ringGeometry args={[19.4, 20.2, 48]} />
          <meshBasicMaterial color={C.danger} />
        </mesh>
      )}
      <Callout anchor={anchor} side={side} text={text} tone={tone} />
    </>
  );
}

/* ---- platform trolley: rimmed deck, lower shelf, 4 swivel casters,
   tubular push handle, carton stack. Wheels spin and dust puffs trail
   behind while moving; stalled draws an orange outline box on the floor;
   last seen renders greyed and semi-transparent. ---- */

const T_DECK_Y = 5.6; // deck plate centre
const T_DECK_TOP = 6.0;
const T_WHEEL_R = 1.05;
const T_CART = { W: 7, H: 6, D: 5.6 };
const DUST_N = 10;
const DUST_LIFE = 1.3;

function M({ c, ghost, rough = 0.7 }: { c: string; ghost?: boolean; rough?: number }) {
  return (
    <meshStandardMaterial
      color={ghost ? "#9ca3af" : c}
      roughness={rough}
      transparent={ghost}
      opacity={ghost ? 0.45 : 1}
    />
  );
}

/* small dust puffs spawned behind a moving trolley (instanced, world space) */
function DustTrail({
  target,
  active,
}: {
  target: React.RefObject<THREE.Group | null>;
  active: boolean;
}) {
  const im = useMemo(() => {
    const geo = new THREE.CircleGeometry(1.7, 10);
    const mat = new THREE.MeshBasicMaterial({
      color: "#cbd5e1",
      transparent: true,
      opacity: 0.55,
      depthWrite: false,
    });
    const m = new THREE.InstancedMesh(geo, mat, DUST_N);
    m.frustumCulled = false;
    return m;
  }, []);
  useEffect(() => () => {
    im.geometry.dispose();
    (im.material as THREE.Material).dispose();
  }, [im]);
  const st = useRef({
    idx: 0,
    acc: 0,
    last: new THREE.Vector3(),
    parts: Array.from({ length: DUST_N }, () => ({ p: new THREE.Vector3(), age: 999 })),
  });
  const dummy = useMemo(() => new THREE.Object3D(), []);
  useFrame((_, delta) => {
    const s = st.current;
    const g = target.current;
    const dt = Math.min(delta, 0.1);
    if (g) {
      const d = g.position.distanceTo(s.last);
      const speed = dt > 0 ? d / dt : 0;
      if (active && speed > 2) {
        s.acc += d;
        if (s.acc > 2.5) {
          s.acc = 0;
          const pt = s.parts[s.idx % DUST_N];
          s.idx++;
          pt.p.set(g.position.x + (Math.random() - 0.5) * 3, 0.35, g.position.z + (Math.random() - 0.5) * 3);
          pt.age = 0;
        }
      }
      s.last.copy(g.position);
    }
    dummy.rotation.set(-Math.PI / 2, 0, 0);
    for (let i = 0; i < DUST_N; i++) {
      const pt = s.parts[i];
      pt.age += dt;
      if (pt.age > DUST_LIFE) {
        dummy.position.set(0, -5, 0);
        dummy.scale.setScalar(0.0001);
      } else {
        const k = pt.age / DUST_LIFE;
        dummy.position.set(pt.p.x, pt.p.y + k * 1.5, pt.p.z);
        dummy.scale.setScalar(1.7 * (1 - k) + 0.5);
      }
      dummy.updateMatrix();
      im.setMatrixAt(i, dummy.matrix);
    }
    im.instanceMatrix.needsUpdate = true;
  });
  return <primitive object={im} />;
}

function Trolley3D({
  trolley,
  cartons,
  stalledFor,
  treatAsLastSeen,
  selected,
  highlighted,
  reduced,
  board,
  onSelectTrolley,
}: {
  trolley: TrolleyState;
  cartons: Carton[];
  stalledFor: number | null;
  treatAsLastSeen: boolean;
  selected: boolean;
  highlighted: boolean;
  reduced: boolean;
  board: Board;
  onSelectTrolley: (id: string) => void;
}) {
  const { over, out } = usePointerCursor();
  const group = useRef<THREE.Group>(null);
  const stack = useRef<THREE.Group>(null);
  const target = useRef(new THREE.Vector3());
  const prevPos = useRef(new THREE.Vector3());
  const wheels = useRef<THREE.Mesh[]>([]);
  // carton drop-in tween: when a carton joins this trolley (WS update), the
  // stack falls the last 8 cm with an ease-out, like the lift setting it down
  const stackBounce = useRef(1);
  const prevCartonIds = useRef<string>("");
  const [tx, , tz] = to3D(board, trolley.x, trolley.y);
  // face the direction of travel: heading from the motion vector between
  // successive targets, eased in useFrame so the trolley turns smoothly
  // parked trolleys face left (towards -x) until they start moving
  const PARKED_HEADING = -Math.PI / 2;
  const desiredRot = useRef<number | null>(PARKED_HEADING);
  const prevTarget = useRef({ x: tx, z: tz });
  useEffect(() => {
    const dx = tx - prevTarget.current.x;
    const dz = tz - prevTarget.current.z;
    // only clear moves turn the trolley; small steps (smooth animation,
    // marker jitter) keep its heading
    if (Math.hypot(dx, dz) > 4) {
      // reversing: keep facing forward while the motion points backwards
      desiredRot.current = trolley.reversing ? Math.atan2(-dx, -dz) : Math.atan2(dx, dz);
    }
    prevTarget.current = { x: tx, z: tz };
  }, [tx, tz]);
  useEffect(() => {
    target.current.set(tx, 0, tz);
    // snap on mount, lerp afterwards
    group.current?.position.set(tx, 0, tz);
    if (group.current) group.current.rotation.y = PARKED_HEADING;
    prevPos.current.set(tx, 0, tz);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
  useEffect(() => {
    target.current.set(tx, 0, tz);
  }, [tx, tz]);
  // a parked trolley the camera isn't currently seeing still looks normal
  const ghost = treatAsLastSeen && false;
  useFrame((_, delta) => {
    const g = group.current;
    if (!g) return;
    if (reduced) {
      g.position.copy(target.current);
    } else {
      g.position.lerp(target.current, Math.min(1, delta / 0.3));
    }
    // spin the wheels by the distance actually travelled (rolling, not sliding)
    const dz = g.position.z - prevPos.current.z;
    prevPos.current.copy(g.position);
    if (!reduced && !ghost && Math.abs(dz) > 0.001) {
      const spin = dz / T_WHEEL_R;
      for (const w of wheels.current) if (w) w.rotation.y += spin;
    }
    // ease the heading toward the direction of travel (shortest arc)
    if (!reduced && !ghost && desiredRot.current !== null) {
      let diff = desiredRot.current - g.rotation.y;
      diff = Math.atan2(Math.sin(diff), Math.cos(diff));
      g.rotation.y += diff * Math.min(1, delta / 0.25);
    }
    // carton drop-in tween (see stackBounce)
    const st = stack.current;
    if (st) {
      if (stackBounce.current < 1) {
        stackBounce.current = Math.min(1, stackBounce.current + delta / 0.45);
        const t = stackBounce.current;
        const e = 1 - Math.pow(1 - t, 3); // ease-out cubic drop
        st.position.y = (1 - e) * 8;
      } else if (st.position.y !== 0) {
        st.position.y = 0;
      }
    }
  });

  const onTrolley = cartons.filter((c) => !c.missing && c.location === trolley.id);
  const cartonIdsKey = onTrolley.map((c) => c.marker_id).join(",");
  useEffect(() => {
    if (prevCartonIds.current !== "") {
      const before = new Set(prevCartonIds.current.split(",").filter(Boolean).map(Number));
      if (onTrolley.some((c) => !before.has(c.marker_id)) && !reduced) {
        stackBounce.current = 0;
      }
    }
    prevCartonIds.current = cartonIdsKey;
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [cartonIdsKey]);
  const boxes: CartonSpec[] = onTrolley.map((c, i) => {
    const col = i % 2 === 0 ? -3.7 : 3.7;
    const row = Math.floor(i / 2) % 2 === 0 ? -2.8 : 2.8;
    const layer = Math.floor(i / 4);
    return { pos: [col, T_DECK_TOP + T_CART.H / 2 + layer * (T_CART.H + 0.2), row], size: [T_CART.W, T_CART.H, T_CART.D], sku: c.sku };
  });
  const status = ghost ? "last_seen" : trolley.status;
  let pill =
    status === "idle"
      ? "Parked"
      : status === "last_seen"
        ? "Parked"
        : "Moving";
  let tone: CalloutTone = "info";
  if (stalledFor !== null) {
    pill = `Stalled ${fmtSeconds(stalledFor)}`;
    tone = "warn";
  }
  const dir = tx >= 0 ? 1 : -1;
  const anchor: Vec3 = [tx, 20, tz];
  const side: Vec3 = [tx + dir * 26, 20, tz];
  const stalledPts: Vec3[] = [
    [-11, -9],
    [11, -9],
    [11, 9],
    [-11, 9],
    [-11, -9],
  ].map(([x, z]) => [x, 0.09, z] as Vec3);

  return (
    <>
      <group
        ref={group}
        onClick={(e) => {
          e.stopPropagation();
          onSelectTrolley(trolley.id);
        }}
        onPointerOver={over}
        onPointerOut={out}
      >
        <mesh position={[0, 8, 0]}>
          <boxGeometry args={[18, 16, 14]} />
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
          /* orange outline box on the floor, like the reference callout */
          <Line points={stalledPts} color={C.delay} lineWidth={2} dashed dashSize={2.2} gapSize={1.4} />
        )}
        {/* deck plate with rim */}
        <mesh position={[0, T_DECK_Y, 0]} castShadow>
          <boxGeometry args={[16, 0.8, 12]} />
          <M c={C.deck} ghost={ghost} />
        </mesh>
        <mesh position={[0, 6.45, 5.6]} castShadow>
          <boxGeometry args={[16.6, 1.3, 0.8]} />
          <M c={C.rim} ghost={ghost} />
        </mesh>
        <mesh position={[0, 6.45, -5.6]} castShadow>
          <boxGeometry args={[16.6, 1.3, 0.8]} />
          <M c={C.rim} ghost={ghost} />
        </mesh>
        <mesh position={[7.9, 6.45, 0]} castShadow>
          <boxGeometry args={[0.8, 1.3, 10.4]} />
          <M c={C.rim} ghost={ghost} />
        </mesh>
        <mesh position={[-7.9, 6.45, 0]} castShadow>
          <boxGeometry args={[0.8, 1.3, 10.4]} />
          <M c={C.rim} ghost={ghost} />
        </mesh>
        {/* lower shelf + corner stems */}
        <mesh position={[0, 2.5, 0]} castShadow>
          <boxGeometry args={[13, 0.6, 9.5]} />
          <M c={C.deck} ghost={ghost} />
        </mesh>
        {[
          [-7, -5],
          [7, -5],
          [-7, 5],
          [7, 5],
        ].map(([x, z], i) => (
          <mesh key={i} position={[x, 3.9, z]}>
            <boxGeometry args={[0.8, 2.6, 0.8]} />
            <M c={C.rim} ghost={ghost} />
          </mesh>
        ))}
        {/* 4 swivel casters: stem, plate, bracket, spinning wheel */}
        {[
          [-6.3, -4.3],
          [6.3, -4.3],
          [-6.3, 4.3],
          [6.3, 4.3],
        ].map(([x, z], i) => (
          <group key={i}>
            <mesh position={[x, 3.7, z]}>
              <boxGeometry args={[0.8, 3, 0.8]} />
              <M c={C.rim} ghost={ghost} />
            </mesh>
            <mesh position={[x, 2.0, z]}>
              <boxGeometry args={[1.7, 0.35, 1.7]} />
              <M c={C.caster} ghost={ghost} />
            </mesh>
            <mesh position={[x, 1.6, z]}>
              <boxGeometry args={[1.3, 0.6, 1.3]} />
              <M c={C.caster} ghost={ghost} />
            </mesh>
            <group position={[x, T_WHEEL_R, z + 0.35]} rotation-z={Math.PI / 2}>
              <mesh
                ref={(m) => {
                  if (m) wheels.current[i] = m;
                }}
                castShadow
              >
                <cylinderGeometry args={[T_WHEEL_R, T_WHEEL_R, 0.8, 14]} />
                <M c={C.wheel} ghost={ghost} rough={0.85} />
              </mesh>
            </group>
          </group>
        ))}
        {/* tubular push handle at the back */}
        {[-7.4, 7.4].map((x) => (
          <mesh key={x} position={[x, 9.55, -6.9]} castShadow>
            <cylinderGeometry args={[0.45, 0.45, 7.5, 10]} />
            <M c={C.handle} ghost={ghost} rough={0.45} />
          </mesh>
        ))}
        <mesh position={[0, 13.3, -6.9]} rotation-z={Math.PI / 2} castShadow>
          <cylinderGeometry args={[0.45, 0.45, 15.7, 10]} />
          <M c={C.handle} ghost={ghost} rough={0.45} />
        </mesh>
        <group ref={stack}>
          <CartonSet items={boxes} ghost={ghost} />
        </group>
      </group>
      <DustTrail target={group} active={!reduced && !ghost && status === "moving"} />
      <Callout anchor={anchor} side={side} text={`${trolley.id} · ${pill}`} tone={tone} />
    </>
  );
}

/* ---- floor arcs: task arrows and missing marks ---- */

function arcPoints(board: Board, from: { x: number; y: number }, to: { x: number; y: number }): THREE.Vector3[] {
  const a = new THREE.Vector3(...to3D(board, from.x, from.y)).setY(0.3);
  const b = new THREE.Vector3(...to3D(board, to.x, to.y)).setY(0.3);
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
  board,
}: {
  task: Task;
  from: { x: number; y: number };
  to: { x: number; y: number };
  board: Board;
}) {
  const points = useMemo(() => arcPoints(board, from, to), [board, from.x, from.y, to.x, to.y]);
  return (
    <>
      <Line points={points} color={C.primary} lineWidth={2.5} dashed dashSize={2.5} gapSize={1.8} />
      <Html position={points[Math.floor(points.length / 2)]} center>
        <div className="map3d-task-label">{taskLabel(task)}</div>
      </Html>
    </>
  );
}

function MissingMark({ at, board }: { at: { x: number; y: number }; board: Board }) {
  const points = useMemo(() => {
    const end = new THREE.Vector3(...to3D(board, at.x, at.y)).setY(0.4);
    const startX = Math.max(0, Math.min(board.w, at.x - 14));
    const startY = Math.max(0, Math.min(board.h, at.y - 14));
    const start = new THREE.Vector3(...to3D(board, startX, startY)).setY(0.4);
    return [start, end];
  }, [at.x, at.y, board]);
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

/* Glide rack positions toward their targets (used when the floor layout
   switches): each rendered rack eases from its previous position to the
   new one instead of jumping. New racks snap into place. */
function useSmoothRacks(racks: Rack[], reduced: boolean): Rack[] {
  const [out, setOut] = useState<Rack[]>(racks);
  const curRef = useRef<Map<string, { x: number; y: number }>>(new Map());
  const targetRef = useRef(racks);

  useEffect(() => {
    targetRef.current = racks;
    const cur = curRef.current;
    for (const r of racks) {
      if (!cur.has(r.id)) cur.set(r.id, { x: r.x, y: r.y }); // new: snap
    }
    if (reduced) {
      for (const r of racks) {
        const c = cur.get(r.id);
        if (c) {
          c.x = r.x;
          c.y = r.y;
        }
      }
      setOut(racks);
      return;
    }
    let raf = 0;
    let first = true;
    const tick = () => {
      let moving = false;
      for (const r of targetRef.current) {
        const c = cur.get(r.id);
        if (!c) continue;
        const dx = r.x - c.x;
        const dy = r.y - c.y;
        if (Math.abs(dx) > 0.15 || Math.abs(dy) > 0.15) {
          c.x += dx * 0.16;
          c.y += dy * 0.16;
          moving = true;
        } else {
          c.x = r.x;
          c.y = r.y;
        }
      }
      if (moving || first) {
        first = false;
        setOut(
          targetRef.current.map((r) => {
            const c = cur.get(r.id);
            return c ? { ...r, x: c.x, y: c.y } : r;
          })
        );
        if (moving) raf = requestAnimationFrame(tick);
      }
    };
    raf = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(raf);
  }, [racks, reduced]);

  return out;
}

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
  /* floor plan size in cm from /state "floor" (overhead frame / marker scale) */
  floor?: FloorSize | null;
  /* dashed search route (floor centre -> first search result), floor cm */
  extraRoute?: { from: { x: number; y: number }; to: { x: number; y: number } } | null;
  /* POST /floor/regenerate (the floor plan is rebuilt on demand, not per frame) */
  onRegenerateFloor?: () => void;
  /* true while the floor scan runs: the button shows the progress */
  floorScanning?: boolean;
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
  floor,
  extraRoute,
  onRegenerateFloor,
  floorScanning,
  onSelectTrolley,
  onSelectRack,
}: Props) {
  const board: Board = floor ?? FALLBACK_FLOOR;
  const [view, setView] = useState<{ name: ViewName; n: number }>({ name: "3d", n: 0 });
  const reduced = useMemo(
    () => window.matchMedia("(prefers-reduced-motion: reduce)").matches,
    []
  );
  const smoothRacks = useSmoothRacks(racks, reduced);
  const rackById = useMemo(() => {
    const m = new Map<string, Rack>();
    for (const r of smoothRacks) m.set(r.id, r);
    return m;
  }, [smoothRacks]);

  // delay alerts: stalled trolley outline + callout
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
    return { x: board.w / 2, y: board.h / 2 };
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
        <Floor board={board} />
        <RackStruct racks={smoothRacks} cartons={cartons} forecastByRack={forecastByRack} board={board} />
        {smoothRacks.map((r) => (
          <RackHit
            key={r.id}
            rack={r}
            cartons={cartons}
            rate={forecastByRack[r.id] ?? 0}
            runout={alerts.some((a) => a.kind === "runout" && a.location === r.id)}
            highlighted={highlightIds.has(r.id)}
            board={board}
            onSelectRack={onSelectRack}
          />
        ))}
        {openTasks.map((t) => (
          <TaskArc key={t.id} task={t} from={boardPoint(t.src)} to={boardPoint(t.dst)} board={board} />
        ))}
        {extraRoute && (
          <Line
            points={[
              new THREE.Vector3(...to3D(board, extraRoute.from.x, extraRoute.from.y)).setY(0.3),
              new THREE.Vector3(...to3D(board, extraRoute.to.x, extraRoute.to.y)).setY(0.3),
            ]}
            color={C.primary}
            lineWidth={2}
            dashed
            dashSize={2.5}
            gapSize={1.8}
          />
        )}
        {missingAlerts.map((a) => (
          <MissingMark key={a.id} at={boardPoint(a.location)} board={board} />
        ))}
        {trolleys.map((t) => (
          <Trolley3D
            key={t.id}
            trolley={t}
            cartons={cartons}
            stalledFor={stalled.get(t.id) ?? null}
            treatAsLastSeen={paused}
            selected={selectedTrolleyId === t.id}
            highlighted={highlightIds.has(t.id)}
            reduced={reduced}
            board={board}
            onSelectTrolley={onSelectTrolley}
          />
        ))}
      </Canvas>

      <div className="map3d-controls" role="group" aria-label="Camera views">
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
        {onRegenerateFloor && (
          <button
            type="button"
            onClick={onRegenerateFloor}
            disabled={floorScanning}
          >
            {floorScanning ? "Scanning floor…" : "Regenerate floor plan"}
          </button>
        )}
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
