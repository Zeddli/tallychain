/* /setup — table calibration without stickers (design: table setup).
   Tab "Racks": shows the latest overhead snapshot (kept in memory on the
   laptop), the user drags a rectangle around each physical rack, names them
   Rack A / Rack B (first = pick face RACK-A), Save posts cm rectangles to
   POST /calibration/racks. Any number of racks 1-4.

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

type Tab = "racks";

const MAX_RACKS = 4;

function rackName(i: number): string {
  return `Rack ${String.fromCharCode(65 + i)}`;
}

export default function Setup() {
  const [tab] = useState<Tab>("racks");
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

  useEffect(() => {
    if (toast === null) return;
    const t = window.setTimeout(() => setToast(null), 2500);
    return () => window.clearTimeout(t);
  }, [toast]);

  /* px <-> cm: the snapshot is the camera frame; floor cm span the frame */
  const cmPerPx = floor && natural ? floor.w / natural.w : null;

  function toCm(r: DragRect): CalRack {
    const x0 = Math.min(r.x0, r.x1);
    const x1 = Math.max(r.x0, r.x1);
    const y0 = Math.min(r.y0, r.y1);
    const y1 = Math.max(r.y0, r.y1);
    const k = cmPerPx ?? 1;
    return {
      id: "",
      x: ((x0 + x1) / 2) * k,
      y: ((y0 + y1) / 2) * k,
      w: (x1 - x0) * k,
      h: (y1 - y0) * k,
    };
  }

  function fromCm(r: CalRack): DragRect {
    const k = cmPerPx ?? 1;
    return {
      x0: (r.x - r.w / 2) / k,
      x1: (r.x + r.w / 2) / k,
      y0: (r.y - r.h / 2) / k,
      y1: (r.y + r.h / 2) / k,
    };
  }

  function stagePoint(e: React.MouseEvent): { x: number; y: number } | null {
    const stage = stageRef.current;
    const img = stage?.querySelector("img");
    if (!stage || !img) return null;
    const rect = img.getBoundingClientRect();
    const scaleX = (natural?.w ?? rect.width) / rect.width;
    const scaleY = (natural?.h ?? rect.height) / rect.height;
    return {
      x: (e.clientX - rect.left) * scaleX,
      y: (e.clientY - rect.top) * scaleY,
    };
  }

  function onDown(e: React.MouseEvent) {
    const p = stagePoint(e);
    if (!p || rects.length >= MAX_RACKS) return;
    dragRef.current = { x0: p.x, y0: p.y, x1: p.x, y1: p.y };
    setRects((rs) => [...rs, dragRef.current as DragRect]);
  }

  function onMove(e: React.MouseEvent) {
    const p = stagePoint(e);
    if (!p || dragRef.current === null) return;
    const cur = dragRef.current;
    cur.x1 = p.x;
    cur.y1 = p.y;
    setRects((rs) => [...rs.slice(0, -1), { ...cur }]);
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

  function removeRect(i: number) {
    setRects((rs) => rs.filter((_, idx) => idx !== i));
  }

  function removeSaved(i: number) {
    // redraw from scratch: saving posts the full list, so dropping a saved
    // rack means marking it deleted locally
    setSavedRacks((rs) => rs.filter((_, idx) => idx !== i));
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
      const all = [...savedRacks, ...rects.map(toCm)];
      await apiPost("/calibration/racks", all);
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
          <button type="button" className="active" role="tab" aria-selected="true">
            Racks
          </button>
        </div>

        {tab === "racks" && (
          <div className="setup-racks">
            <p className="t-body" style={{ color: "var(--ink-muted)" }}>
              Drag a rectangle around each physical rack on the snapshot, in
              reading order: the first one becomes Rack A, the pick face. Save
              when done (1-4 racks).
            </p>
            <div className="setup-toolbar">
              <button type="button" className="btn btn-secondary" onClick={refresh}>
                <RefreshCw size={16} /> Refresh snapshot
              </button>
              <button
                type="button"
                className="btn btn-primary"
                onClick={save}
                disabled={saving}
              >
                Save {drawnTotal > 0 ? `(${drawnTotal})` : ""}
              </button>
            </div>

            {imgOk === false && (
              <div className="banner-warn">
                No snapshot yet. Start the overhead camera worker with
                <code> python -m vision.worker --source http://&lt;phone-ip&gt;:8080/video</code>
                , then refresh.
              </div>
            )}

            <div className="setup-stage" ref={stageRef} onMouseDown={onDown} onMouseMove={onMove} onMouseUp={onUp}>
              <img
                src={`${API_BASE}/calibration/snapshot?cam=overhead&t=${snapTs}`}
                alt="Overhead camera snapshot"
                onLoad={(e) => {
                  const img = e.currentTarget;
                  setNatural({ w: img.naturalWidth, h: img.naturalHeight });
                  setImgOk(true);
                }}
                onError={() => setImgOk(false)}
              />
              {/* saved racks (green) + new rects (blue), positioned in % of the frame */}
              {savedRacks.map((r, i) => {
                const d = fromCm(r);
                return (
                  <Rect
                    key={`s${i}`}
                    d={d}
                    natural={natural}
                    label={rackName(i)}
                    tone="saved"
                  />
                );
              })}
              {rects.map((d, i) => (
                <Rect
                  key={`n${i}`}
                  d={d}
                  natural={natural}
                  label={rackName(savedRacks.length + i)}
                  tone="new"
                  onRemove={() => removeRect(i)}
                />
              ))}
            </div>

            {savedRacks.length > 0 && (
              <ul className="setup-rack-list">
                {savedRacks.map((r, i) => (
                  <li key={r.id}>
                    <strong>{rackName(i)}</strong>
                    <span>
                      {r.w.toFixed(1)} × {r.h.toFixed(1)} cm at ({r.x.toFixed(1)},{" "}
                      {r.y.toFixed(1)})
                    </span>
                    <button
                      type="button"
                      className="btn btn-text"
                      onClick={() => removeSaved(i)}
                      aria-label={`Remove ${rackName(i)}`}
                    >
                      <Trash2 size={16} />
                    </button>
                  </li>
                ))}
              </ul>
            )}
          </div>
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
