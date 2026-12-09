/* /setup — table calibration without stickers (design: table setup).
   Tab "Racks": shows the latest overhead snapshot (kept in memory on the
   laptop), the user drags a rectangle around each physical rack, names them
   Rack A / Rack B (first = pick face RACK-A), Save posts cm rectangles to
   POST /calibration/racks. Any number of racks 1-4.

   Tab "Rack camera": snapshot from the rack camera worker; the user clicks
   the y position of each shelf surface (4 clicks, top shelf first) and then
   the left/right x limits, per rack. Saved to POST /calibration/rackcam;
   the rack worker uses these lines instead of shelf markers.

   px -> cm conversion uses the floor size from /state: the snapshot IS the
   overhead camera frame, so image px scale linearly with floor cm. */

import { useCallback, useEffect, useRef, useState } from "react";
import { ChevronLeft, RefreshCw, Trash2 } from "lucide-react";
import { API_BASE, apiGet, apiPost } from "../api";
import type { FloorSize } from "../types";

interface CalRack {
  id: string;
  x: number; // centre, cm
  y: number;
  w: number;
  h: number;
}

interface DragRect {
  x0: number; // px in natural image space
  y0: number;
  x1: number;
  y1: number;
}

interface ShelfLine {
  y: number; // rack-camera px
  x0: number;
  x1: number;
}

type Tab = "racks" | "rackcam";

const MAX_RACKS = 4;
const RACK_LEVELS = 4;

function rackName(i: number): string {
  return `Rack ${String.fromCharCode(65 + i)}`;
}

export default function Setup() {
  const [tab, setTab] = useState<Tab>("racks");
  const [floor, setFloor] = useState<FloorSize | null>(null);
  const [savedRacks, setSavedRacks] = useState<CalRack[]>([]);
  const [rects, setRects] = useState<DragRect[]>([]);
  const [imgOk, setImgOk] = useState<boolean | null>(null); // null = loading
  const [natural, setNatural] = useState<{ w: number; h: number } | null>(null);
  const [snapTs, setSnapTs] = useState(() => Date.now());
  const [toast, setToast] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const dragRef = useRef<DragRect | null>(null);
  const stageRef = useRef<HTMLDivElement>(null);

  const refresh = useCallback(() => {
    apiGet<{ floor: FloorSize }>("/state")
      .then((s) => setFloor(s.floor))
      .catch(() => setFloor(null));
    apiGet<{ racks: CalRack[] }>("/calibration/racks")
      .then((r) => setSavedRacks(r.racks))
      .catch(() => setSavedRacks([]));
    setSnapTs(Date.now());
    setImgOk(null);
  }, []);

  useEffect(() => {
    refresh();
  }, [refresh]);

  // live view: pull a fresh frame every second (no manual refresh needed)
  useEffect(() => {
    const t = window.setInterval(() => setSnapTs(Date.now()), 1000);
    return () => window.clearInterval(t);
  }, []);

  useEffect(() => {
    if (toast === null) return;
    const t = window.setTimeout(() => setToast(null), 2500);
    return () => window.clearTimeout(t);
  }, [toast]);

  return (
    <div className="setup">
      <header className="topbar">
        <div className="topbar-brand">TallyChain setup</div>
        <nav className="topbar-nav" aria-label="Setup">
          <a className="active" href="/setup">
            Set up racks
          </a>
        </nav>
        <div className="topbar-conn" />
      </header>

      <div className="setup-body">
        <div className="setup-tabs" role="tablist" aria-label="Setup sections">
          <button
            type="button"
            className={tab === "racks" ? "active" : undefined}
            role="tab"
            aria-selected={tab === "racks"}
            onClick={() => setTab("racks")}
          >
            Racks
          </button>
          <button
            type="button"
            className={tab === "rackcam" ? "active" : undefined}
            role="tab"
            aria-selected={tab === "rackcam"}
            onClick={() => setTab("rackcam")}
          >
            Rack camera
          </button>
        </div>

        {tab === "racks" && (
          <RacksTab
            floor={floor}
            savedRacks={savedRacks}
            setSavedRacks={setSavedRacks}
            refresh={refresh}
            imgOk={imgOk}
            setImgOk={setImgOk}
            natural={natural}
            setNatural={setNatural}
            snapTs={snapTs}
            setToast={setToast}
            saving={saving}
            setSaving={setSaving}
            stageRef={stageRef}
            dragRef={dragRef}
            rects={rects}
            setRects={setRects}
          />
        )}
        {tab === "rackcam" && (
          <RackCamTab
            savedRacks={savedRacks}
            snapTs={snapTs}
            refresh={refresh}
            setToast={setToast}
          />
        )}

        <footer className="footer">
          <a className="btn btn-text" href="/dashboard">
            <ChevronLeft size={18} /> Back to dashboard
          </a>
        </footer>
      </div>

      {toast && <div className="toast">{toast}</div>}
    </div>
  );
}

/* ---- shared snapshot stage ---- */

function SnapshotStage({
  cam,
  snapTs,
  imgOk,
  setImgOk,
  setNatural,
  stageRef,
  onDown,
  onMove,
  onUp,
  children,
}: {
  cam: "overhead" | "rack";
  snapTs: number;
  imgOk: boolean | null;
  setImgOk: (v: boolean | null) => void;
  setNatural: (n: { w: number; h: number } | null) => void;
  stageRef?: React.RefObject<HTMLDivElement | null>;
  onDown?: (e: React.MouseEvent) => void;
  onMove?: (e: React.MouseEvent) => void;
  onUp?: () => void;
  children?: React.ReactNode;
}) {
  // live view: the backend's MJPEG relay of the camera stream (the camera
  // itself allows a single client, held by the vision worker). On error,
  // fall back to 1 s snapshot polling.
  const [useStream, setUseStream] = useState(true);
  return (
    <>
      {imgOk === false && (
        <div className="banner-warn">
          No snapshot yet. Start the camera worker with
          <code> python -m vision.worker --source http://&lt;ip&gt;:81/stream</code>
          , then refresh.
        </div>
      )}
      <div className="setup-stage" ref={stageRef} onMouseDown={onDown} onMouseMove={onMove} onMouseUp={onUp}>
        <img
          src={
            useStream
              ? `${API_BASE}/camera/stream?cam=${cam}`
              : `${API_BASE}/calibration/snapshot?cam=${cam}&t=${snapTs}`
          }
          draggable={false}
          alt={`${cam} camera snapshot`}
          onLoad={(e) => {
            const img = e.currentTarget;
            setNatural({ w: img.naturalWidth, h: img.naturalHeight });
            setImgOk(true);
          }}
          onError={() => {
            if (useStream) setUseStream(false); // relay dropped: fall back to snapshots
            else setImgOk(false);
          }}
        />
        {children}
      </div>
    </>
  );
}

/* ---- racks tab ---- */

function RacksTab({
  floor,
  savedRacks,
  setSavedRacks,
  refresh,
  imgOk,
  setImgOk,
  natural,
  setNatural,
  snapTs,
  setToast,
  saving,
  setSaving,
  stageRef,
  dragRef,
  rects,
  setRects,
}: {
  floor: FloorSize | null;
  savedRacks: CalRack[];
  setSavedRacks: React.Dispatch<React.SetStateAction<CalRack[]>>;
  refresh: () => void;
  imgOk: boolean | null;
  setImgOk: (v: boolean | null) => void;
  natural: { w: number; h: number } | null;
  setNatural: (n: { w: number; h: number } | null) => void;
  snapTs: number;
  setToast: (s: string | null) => void;
  saving: boolean;
  setSaving: (v: boolean) => void;
  stageRef: React.RefObject<HTMLDivElement | null>;
  dragRef: React.MutableRefObject<DragRect | null>;
  rects: DragRect[];
  setRects: React.Dispatch<React.SetStateAction<DragRect[]>>;
}) {
  /* px <-> cm: the snapshot is the camera frame; floor cm span the frame */
  const cmPerPx = floor && natural ? floor.w / natural.w : null;

  function toCm(r: DragRect): CalRack {
    const x0 = Math.min(r.x0, r.x1);
    const x1 = Math.max(r.x0, r.x1);
    const y0 = Math.min(r.y0, r.y1);
    const y1 = Math.max(r.y0, r.y1);
    const k = cmPerPx ?? 1;
    return { id: "", x: ((x0 + x1) / 2) * k, y: ((y0 + y1) / 2) * k, w: (x1 - x0) * k, h: (y1 - y0) * k };
  }

  function fromCm(r: CalRack): DragRect {
    const k = cmPerPx ?? 1;
    return { x0: (r.x - r.w / 2) / k, x1: (r.x + r.w / 2) / k, y0: (r.y - r.h / 2) / k, y1: (r.y + r.h / 2) / k };
  }

  function stagePoint(e: React.MouseEvent): { x: number; y: number } | null {
    const stage = stageRef.current;
    const img = stage?.querySelector("img");
    if (!stage || !img) return null;
    const rect = img.getBoundingClientRect();
    const scaleX = (natural?.w ?? rect.width) / rect.width;
    const scaleY = (natural?.h ?? rect.height) / rect.height;
    return { x: (e.clientX - rect.left) * scaleX, y: (e.clientY - rect.top) * scaleY };
  }

  function onDown(e: React.MouseEvent) {
    const p = stagePoint(e);
    if (!p || rects.length + savedRacks.length >= MAX_RACKS) return;
    dragRef.current = { x0: p.x, y0: p.y, x1: p.x, y1: p.y };
    setRects((rs) => [...rs, dragRef.current as DragRect]);
  }

  function onMove(e: React.MouseEvent) {
    const p = stagePoint(e);
    const cur = dragRef.current;
    if (!p || cur === null) return;
    const updated: DragRect = { x0: cur.x0, y0: cur.y0, x1: p.x, y1: p.y };
    setRects((rs) => [...rs.slice(0, -1), updated]);
  }

  function onUp() {
    if (dragRef.current === null) return;
    const r = dragRef.current;
    dragRef.current = null;
    // discard accidental single-click "rects"
    if (Math.abs(r.x1 - r.x0) < 5 || Math.abs(r.y1 - r.y0) < 5) {
      setRects((rs) => rs.slice(0, -1));
    }
  }

  const drawnTotal = savedRacks.length + rects.length;

  async function save() {
    if (drawnTotal === 0) {
      setToast("Draw at least one rack first");
      return;
    }
    if (drawnTotal > MAX_RACKS) {
      setToast(`Keep it to ${MAX_RACKS} racks`);
      return;
    }
    setSaving(true);
    try {
      await apiPost("/calibration/racks", [...savedRacks, ...rects.map(toCm)]);
      setRects([]);
      setToast("Racks saved");
      refresh();
    } catch (err) {
      setToast(err instanceof Error ? err.message : "Save failed");
    } finally {
      setSaving(false);
    }
  }

  return (
    <div className="setup-racks">
      <p className="t-body" style={{ color: "var(--ink-muted)" }}>
        Drag a rectangle around each physical rack on the snapshot, in reading
        order: the first one becomes Rack A, the pick face. Save when done
        (1-4 racks).
      </p>
      <div className="setup-toolbar">
        <button type="button" className="btn btn-secondary" onClick={refresh}>
          <RefreshCw size={16} /> Refresh snapshot
        </button>
        <button type="button" className="btn btn-primary" onClick={save} disabled={saving}>
          Save {drawnTotal > 0 ? `(${drawnTotal})` : ""}
        </button>
      </div>

      <SnapshotStage
        cam="overhead"
        snapTs={snapTs}
        imgOk={imgOk}
        setImgOk={setImgOk}
        setNatural={setNatural}
        stageRef={stageRef}
        onDown={onDown}
        onMove={onMove}
        onUp={onUp}
      >
        {/* saved racks (green) + new rects (blue), positioned in % of the frame */}
        {savedRacks.map((r, i) => (
          <Rect key={`s${i}`} d={fromCm(r)} natural={natural} label={rackName(i)} tone="saved" />
        ))}
        {rects.map((d, i) => (
          <Rect
            key={`n${i}`}
            d={d}
            natural={natural}
            label={rackName(savedRacks.length + i)}
            tone="new"
            onRemove={() => setRects((rs) => rs.filter((_, idx) => idx !== i))}
          />
        ))}
      </SnapshotStage>

      {savedRacks.length > 0 && (
        <ul className="setup-rack-list">
          {savedRacks.map((r, i) => (
            <li key={r.id}>
              <strong>{rackName(i)}</strong>
              <span>
                {r.w.toFixed(1)} × {r.h.toFixed(1)} cm at ({r.x.toFixed(1)}, {r.y.toFixed(1)})
              </span>
              <button
                type="button"
                className="btn btn-text"
                onClick={() => setSavedRacks((rs) => rs.filter((_, idx) => idx !== i))}
                aria-label={`Remove ${rackName(i)}`}
              >
                <Trash2 size={16} />
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

/* ---- rack camera tab: shelf lines per rack ---- */

function RackCamTab({
  savedRacks,
  snapTs,
  refresh,
  setToast,
}: {
  savedRacks: CalRack[];
  snapTs: number;
  refresh: () => void;
  setToast: (s: string | null) => void;
}) {
  const [rackId, setRackId] = useState(savedRacks[0]?.id ?? "");
  const [clicks, setClicks] = useState<{ x: number; y: number }[]>([]);
  const [saved, setSaved] = useState<Record<string, { lines: ShelfLine[] }>>({});
  const [imgOk, setImgOk] = useState<boolean | null>(null);
  const [natural, setNatural] = useState<{ w: number; h: number } | null>(null);
  const stageRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!rackId && savedRacks.length > 0) setRackId(savedRacks[0].id);
  }, [savedRacks, rackId]);

  useEffect(() => {
    apiGet<{ rackcam: Record<string, { lines: ShelfLine[] }> }>("/calibration/rackcam")
      .then((r) => setSaved(r.rackcam))
      .catch(() => setSaved({}));
  }, []);

  function stagePoint(e: React.MouseEvent): { x: number; y: number } | null {
    const stage = stageRef.current;
    const img = stage?.querySelector("img");
    if (!stage || !img) return null;
    const rect = img.getBoundingClientRect();
    const scaleX = (natural?.w ?? rect.width) / rect.width;
    const scaleY = (natural?.h ?? rect.height) / rect.height;
    return { x: (e.clientX - rect.left) * scaleX, y: (e.clientY - rect.top) * scaleY };
  }

  function onClick(e: React.MouseEvent) {
    const p = stagePoint(e);
    if (!p) return;
    setClicks((cs) => (cs.length >= RACK_LEVELS + 2 ? cs : [...cs, p]));
  }

  const phase =
    clicks.length < RACK_LEVELS
      ? `Click the shelf surface of level ${RACK_LEVELS - clicks.length} of ${RACK_LEVELS} (top shelf first)`
      : clicks.length === RACK_LEVELS
        ? "Click the LEFT x limit of the rack"
        : clicks.length === RACK_LEVELS + 1
          ? "Click the RIGHT x limit of the rack"
          : "Ready to save";

  const collected: ShelfLine[] | null =
    clicks.length === RACK_LEVELS + 2
      ? [...clicks.slice(0, RACK_LEVELS)] // top-first ...
          .reverse() // ... stored bottom-first (level 1 = floor shelf)
          .map((p) => ({ y: p.y, x0: Math.min(clicks[4].x, clicks[5].x), x1: Math.max(clicks[4].x, clicks[5].x) }))
      : null;

  async function save() {
    if (!rackId || collected === null) {
      setToast("Finish the clicks first");
      return;
    }
    const payload = { ...saved, [rackId]: { lines: collected } };
    try {
      const r = await apiPost<{ rackcam: Record<string, { lines: ShelfLine[] }> }>(
        "/calibration/rackcam",
        payload
      );
      setSaved(r.rackcam);
      setClicks([]);
      setToast("Shelf lines saved");
      refresh();
    } catch (err) {
      setToast(err instanceof Error ? err.message : "Save failed");
    }
  }

  const linesForRack = saved[rackId]?.lines ?? [];
  const savedXs = linesForRack.length > 0 ? { x0: linesForRack[0].x0, x1: linesForRack[0].x1 } : null;

  return (
    <div className="setup-racks">
      {savedRacks.length === 0 ? (
        <div className="banner-warn">
          Calibrate the racks first on the "Racks" tab — the shelf lines are
          saved per rack.
        </div>
      ) : (
        <>
          <p className="t-body" style={{ color: "var(--ink-muted)" }}>
            For each rack: click each shelf surface from the top shelf down (4
            lines), then the left and right x limits. The rack camera worker
            uses these lines to tell which level a carton sits on; shelf
            markers remain a fallback when they are seen.
          </p>
          <div className="setup-toolbar">
            <label className="t-body">
              Rack{" "}
              <select value={rackId} onChange={(e) => { setRackId(e.target.value); setClicks([]); }}>
                {savedRacks.map((r, i) => (
                  <option key={r.id} value={r.id}>
                    {rackName(i)} ({r.id})
                  </option>
                ))}
              </select>
            </label>
            <button type="button" className="btn btn-secondary" onClick={refresh}>
              <RefreshCw size={16} /> Refresh snapshot
            </button>
            <button
              type="button"
              className="btn btn-primary"
              onClick={save}
              disabled={collected === null}
            >
              Save shelf lines
            </button>
            {clicks.length > 0 && (
              <button type="button" className="btn btn-text" onClick={() => setClicks([])}>
                Restart clicks
              </button>
            )}
          </div>
          <div className="hint-line">
            <span>{phase}</span>
          </div>

          <SnapshotStage
            cam="rack"
            snapTs={snapTs}
            imgOk={imgOk}
            setImgOk={setImgOk}
            setNatural={setNatural}
            stageRef={stageRef}
            onDown={onClick}
          >
            {/* saved lines (green), current clicks (blue) */}
            {linesForRack.map((l, i) => (
              <LineEl key={`s${i}`} line={l} natural={natural} tone="saved" />
            ))}
            {savedXs &&
              linesForRack.length > 0 &&
              [savedXs.x0, savedXs.x1].map((x, i) => (
                <XLim key={`x${i}`} x={x} natural={natural} tone="saved" />
              ))}
            {clicks.slice(0, RACK_LEVELS).map((p, i) => (
              <div
                key={`c${i}`}
                className="setup-click"
                style={{ left: `${(p.x / (natural?.w ?? 1)) * 100}%`, top: `${(p.y / (natural?.h ?? 1)) * 100}%` }}
              >
                L{RACK_LEVELS - i}
              </div>
            ))}
            {clicks.length > RACK_LEVELS &&
              clicks.slice(RACK_LEVELS).map((p, i) => (
                <div
                  key={`x${i}`}
                  className="setup-xclick"
                  style={{ left: `${(p.x / (natural?.w ?? 1)) * 100}%` }}
                />
              ))}
            {collected &&
              [...collected].reverse().map((l, i) => (
                <LineEl key={`n${i}`} line={l} natural={natural} tone="new" />
              ))}
          </SnapshotStage>
        </>
      )}
    </div>
  );
}

function Rect({
  d,
  natural,
  label,
  tone,
  onRemove,
}: {
  d: DragRect;
  natural: { w: number; h: number } | null;
  label: string;
  tone: "saved" | "new";
  onRemove?: () => void;
}) {
  const nw = natural?.w ?? 1;
  const nh = natural?.h ?? 1;
  const x = Math.min(d.x0, d.x1);
  const y = Math.min(d.y0, d.y1);
  const w = Math.abs(d.x1 - d.x0);
  const h = Math.abs(d.y1 - d.y0);
  return (
    <div
      className={`setup-rect ${tone}`}
      style={{
        left: `${(x / nw) * 100}%`,
        top: `${(y / nh) * 100}%`,
        width: `${(w / nw) * 100}%`,
        height: `${(h / nh) * 100}%`,
      }}
    >
      <span className="setup-rect-label">{label}</span>
      {onRemove && (
        <button type="button" className="setup-rect-del" onClick={onRemove} aria-label="Remove">
          <Trash2 size={14} />
        </button>
      )}
    </div>
  );
}

function LineEl({
  line,
  natural,
  tone,
}: {
  line: ShelfLine;
  natural: { w: number; h: number } | null;
  tone: "saved" | "new";
}) {
  const nw = natural?.w ?? 1;
  const nh = natural?.h ?? 1;
  return (
    <div
      className={`setup-line ${tone}`}
      style={{
        left: `${(line.x0 / nw) * 100}%`,
        width: `${((line.x1 - line.x0) / nw) * 100}%`,
        top: `${(line.y / nh) * 100}%`,
      }}
    />
  );
}

function XLim({ x, natural, tone }: { x: number; natural: { w: number; h: number } | null; tone: "saved" | "new" }) {
  return (
    <div
      className={`setup-xlim ${tone}`}
      style={{ left: `${(x / (natural?.w ?? 1)) * 100}%` }}
    />
  );
}
