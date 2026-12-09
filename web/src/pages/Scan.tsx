/* /scan — move a carton by scanning its sticker (demo mode: the cameras
   never move cartons, only a phone scan does). Flow: big destination buttons
   (T1, RACK-A, RACK-B), "Scan sticker" opens the phone camera, the photo is
   uploaded to the laptop backend which decodes the ArUco ids (same detector
   as vision/, trolley markers ignored) and applies POST /scan per carton.
   A manual number field + Assign is the fallback when the photo has no
   readable marker. The result shows big ("Carton 104 → T1"). */

import { useRef, useState } from "react";
import { ChevronLeft } from "lucide-react";
import { API_BASE } from "../api";
import { fmtPlace } from "../format";

const DESTINATIONS = ["T1", "RACK-A", "RACK-B"];

interface Applied {
  carton: number;
  sku: string;
  location: string;
}

function resultLine(r: Applied): string {
  return `Carton ${r.carton} → ${fmtPlace(r.location)}`;
}

export default function Scan() {
  const [to, setTo] = useState<string | null>(null);
  const [results, setResults] = useState<Applied[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [manual, setManual] = useState("");
  const inputRef = useRef<HTMLInputElement>(null);

  function choose(dest: string) {
    setTo(dest);
    setResults([]);
    setError(null);
    setManual("");
  }

  async function postJson(path: string, body: unknown): Promise<unknown> {
    const res = await fetch(`${API_BASE}${path}`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
    if (!res.ok) throw new Error(String(res.status));
    return await res.json();
  }

  async function uploadPhoto(file: File) {
    if (to === null) return;
    setBusy(true);
    setError(null);
    try {
      const body = new FormData();
      body.append("to", to);
      body.append("image", file);
      const res = await fetch(`${API_BASE}/scan/photo`, { method: "POST", body });
      if (!res.ok) throw new Error(String(res.status));
      const data = (await res.json()) as { applied: Applied[] };
      setResults((prev) => [...data.applied, ...prev]);
      if (data.applied.length === 0) {
        setError("No sticker found in the photo — type the carton number below.");
      }
    } catch {
      setError("Could not reach the warehouse laptop. Try again.");
    } finally {
      setBusy(false);
    }
  }

  async function assignManual() {
    const id = manual.trim();
    if (id === "" || to === null) return;
    setBusy(true);
    setError(null);
    try {
      const c = (await postJson("/scan", { carton: id, to })) as {
        marker_id: number;
        sku: string;
      };
      setResults((prev) => [
        { carton: c.marker_id, sku: c.sku, location: to },
        ...prev,
      ]);
      setManual("");
    } catch {
      setError("Assign failed — check the number (100-249) and try again.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="phone-page">
      <button type="button" className="btn btn-text picker-back" onClick={() => window.history.back()}>
        <ChevronLeft size={20} /> Back
      </button>
      <h1 className="t-title">Move cartons</h1>

      <div className="picker-places">
        {DESTINATIONS.map((dest) => (
          <button
            key={dest}
            type="button"
            className={`place-tile ${to === dest ? "active" : ""}`}
            onClick={() => choose(dest)}
          >
            {fmtPlace(dest)}
          </button>
        ))}
      </div>

      {to !== null && (
        <>
          <input
            ref={inputRef}
            type="file"
            accept="image/*"
            capture="environment"
            hidden
            onChange={(e) => {
              const f = e.target.files?.[0];
              if (f) void uploadPhoto(f);
              e.target.value = "";
            }}
          />
          <div className="runner-actions">
            <button
              type="button"
              className="btn btn-primary phone-primary"
              disabled={busy}
              onClick={() => inputRef.current?.click()}
            >
              {busy ? "Working…" : "Scan sticker"}
            </button>
          </div>

          {results.map((r, i) => (
            <div className="scan-result t-title" key={`${r.carton}-${i}`}>
              {resultLine(r)}
            </div>
          ))}

          <div className="scan-manual">
            <span className="t-label">No sticker? Type the carton number</span>
            <div className="scan-manual-row">
              <input
                className="scan-number"
                type="number"
                inputMode="numeric"
                placeholder="104"
                value={manual}
                onChange={(e) => setManual(e.target.value)}
              />
              <button
                type="button"
                className="btn btn-secondary"
                disabled={busy || manual.trim() === ""}
                onClick={() => void assignManual()}
              >
                Assign
              </button>
            </div>
          </div>

          {error !== null && (
            <div className="t-body" style={{ color: "var(--danger)" }}>
              {error}
            </div>
          )}
        </>
      )}
    </div>
  );
}
