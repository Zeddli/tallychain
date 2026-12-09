/* /scan — move a carton by scanning its sticker (demo mode: the cameras
   never move cartons, only a phone scan does). Flow: "Scan sticker" opens
   the phone camera, the photo goes to POST /scan/identify which reads the
   ArUco ids without changing anything, each found carton shows as a card
   with its trolley assign buttons (POST /scan), then a big confirmation.
   A manual number field is the fallback when the photo has no readable
   marker. */

import { useEffect, useRef, useState } from "react";
import { ChevronLeft } from "lucide-react";
import { API_BASE, apiGet } from "../api";

interface Identified {
  marker_id: number;
  sku: string;
  location: string | null;
  level: number | null;
  location_label: string;
}

interface Trolley {
  id: string;
}

type Phase =
  | { kind: "scan" }
  | { kind: "live" }
  | { kind: "identify"; found: Identified[] }
  | { kind: "assigned"; carton: number; to: string };

export default function Scan() {
  const [phase, setPhase] = useState<Phase>({ kind: "scan" });
  const [trolleys, setTrolleys] = useState<Trolley[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [manualOpen, setManualOpen] = useState(false);
  const [manual, setManual] = useState("");
  const inputRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    apiGet<{ trolleys: Trolley[] }>("/state")
      .then((s) => setTrolleys(s.trolleys))
      .catch(() => setError("Could not reach the warehouse laptop. Try again."));
  }, []);

  async function identify(file: File) {
    setBusy(true);
    setError(null);
    try {
      const body = new FormData();
      body.append("image", file);
      const res = await fetch(`${API_BASE}/scan/identify`, { method: "POST", body });
      if (!res.ok) throw new Error(String(res.status));
      const data = (await res.json()) as { cartons: Identified[] };
      setPhase({ kind: "identify", found: data.cartons });
    } catch {
      setError("Could not reach the warehouse laptop. Try again.");
    } finally {
      setBusy(false);
    }
  }

  async function assign(carton: number, to: string) {
    setBusy(true);
    setError(null);
    try {
      const res = await fetch(`${API_BASE}/scan`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ carton, to }),
      });
      if (!res.ok) throw new Error(String(res.status));
      setPhase({ kind: "assigned", carton, to });
      setManual("");
      setManualOpen(false);
    } catch {
      setError("Assign failed — check the number (100-249) and try again.");
    } finally {
      setBusy(false);
    }
  }

  function manualId(): number | null {
    const s = manual.trim();
    return s !== "" && /^\d+$/.test(s) ? Number(s) : null;
  }

  // live in-page camera when the browser allows it (https), else the
  // camera app via the file input
  function startScan() {
    setError(null);
    if (window.isSecureContext && typeof navigator.mediaDevices?.getUserMedia === "function") {
      setPhase({ kind: "live" });
    } else {
      inputRef.current?.click();
    }
  }

  function scanAgain() {
    startScan();
  }

  function scanNext() {
    setPhase({ kind: "scan" });
    setError(null);
  }

  function assignButtons(carton: number | null) {
    return trolleys.map((t) => (
      <button
        key={t.id}
        type="button"
        className="btn btn-primary phone-primary"
        disabled={busy || (carton === null && manualId() === null)}
        onClick={() => {
          const id = carton ?? manualId();
          if (id !== null) void assign(id, t.id);
        }}
      >
        {busy ? "Working…" : `Assign to ${t.id}`}
      </button>
    ));
  }

  return (
    <div className="phone-page">
      <button type="button" className="btn btn-text picker-back" onClick={() => window.history.back()}>
        <ChevronLeft size={20} /> Back
      </button>
      <h1 className="t-title">Move cartons</h1>

      <input
        ref={inputRef}
        type="file"
        accept="image/*"
        capture="environment"
        hidden
        onChange={(e) => {
          const f = e.target.files?.[0];
          if (f) void identify(f);
          e.target.value = "";
        }}
      />

      {phase.kind === "scan" && (
        <div className="runner-actions">
          <button
            type="button"
            className="btn btn-primary phone-primary"
            disabled={busy}
            onClick={startScan}
          >
            {busy ? "Working…" : "Scan sticker"}
          </button>
        </div>
      )}

      {phase.kind === "live" && (
        <LiveScanner
          onFound={(found) => setPhase({ kind: "identify", found })}
          onCancel={() => setPhase({ kind: "scan" })}
          onFail={() => {
            setPhase({ kind: "scan" });
            inputRef.current?.click();
          }}
        />
      )}

      {phase.kind === "identify" && phase.found.length === 0 && (
        <div className="picker-result">
          <div className="t-body">No sticker found — try again closer, in good light.</div>
          <button
            type="button"
            className="btn btn-primary phone-primary"
            disabled={busy}
            onClick={scanAgain}
          >
            Scan again
          </button>
        </div>
      )}

      {phase.kind === "identify" &&
        phase.found.map((c) => (
          <div className="scan-card" key={c.marker_id}>
            <div className="scan-card-sku">{c.sku}</div>
            <div className="t-body">Carton {c.marker_id}</div>
            <div className="scan-card-sub t-label">{c.location_label}</div>
            <div className="scan-card-actions">{assignButtons(c.marker_id)}</div>
          </div>
        ))}

      {phase.kind === "assigned" && (
        <div className="picker-result">
          <div className="scan-result t-title">
            Carton {phase.carton} → {phase.to}
          </div>
          <button
            type="button"
            className="btn btn-primary phone-primary"
            onClick={scanNext}
          >
            Scan next
          </button>
        </div>
      )}

      {phase.kind !== "assigned" && !manualOpen && (
        <button
          type="button"
          className="btn btn-text scan-manual-link"
          onClick={() => setManualOpen(true)}
        >
          Type the number instead
        </button>
      )}

      {phase.kind !== "assigned" && manualOpen && (
        <div className="scan-manual">
          <div className="scan-manual-row">
            <input
              className="scan-number"
              type="number"
              inputMode="numeric"
              placeholder="104"
              value={manual}
              onChange={(e) => setManual(e.target.value)}
            />
          </div>
          <div className="scan-card-actions">{assignButtons(null)}</div>
        </div>
      )}

      {error !== null && (
        <div className="t-body" style={{ color: "var(--danger)" }}>
          {error}
        </div>
      )}
    </div>
  );
}


/* Live camera: shows the back camera in the page and sends a frame to
   /scan/identify about twice a second until a sticker is read. */
function LiveScanner({
  onFound,
  onCancel,
  onFail,
}: {
  onFound: (found: Identified[]) => void;
  onCancel: () => void;
  onFail: () => void;
}) {
  const videoRef = useRef<HTMLVideoElement>(null);
  const [hint, setHint] = useState("Point the camera at the sticker");

  useEffect(() => {
    let stream: MediaStream | null = null;
    let stopped = false;
    let timer: number | undefined;
    const canvas = document.createElement("canvas");

    async function tick() {
      if (stopped) return;
      const v = videoRef.current;
      if (v && v.videoWidth > 0) {
        const scale = Math.min(1, 1280 / v.videoWidth);
        canvas.width = Math.round(v.videoWidth * scale);
        canvas.height = Math.round(v.videoHeight * scale);
        canvas.getContext("2d")?.drawImage(v, 0, 0, canvas.width, canvas.height);
        const blob: Blob | null = await new Promise((r) => canvas.toBlob(r, "image/jpeg", 0.85));
        if (blob && !stopped) {
          try {
            const body = new FormData();
            body.append("image", blob, "frame.jpg");
            const res = await fetch(`${API_BASE}/scan/identify`, { method: "POST", body });
            if (res.ok) {
              const data = (await res.json()) as { cartons: Identified[] };
              if (data.cartons.length > 0 && !stopped) {
                stopped = true;
                onFound(data.cartons);
                return;
              }
            }
          } catch {
            setHint("Reconnecting to the warehouse laptop…");
          }
        }
      }
      if (!stopped) timer = window.setTimeout(tick, 450);
    }

    navigator.mediaDevices
      .getUserMedia({ video: { facingMode: "environment", width: { ideal: 1920 }, height: { ideal: 1080 } }, audio: false })
      .then((s) => {
        if (stopped) {
          s.getTracks().forEach((t) => t.stop());
          return;
        }
        stream = s;
        const v = videoRef.current;
        if (v) {
          v.srcObject = s;
          void v.play();
        }
        timer = window.setTimeout(tick, 600);
      })
      .catch(() => onFail());

    return () => {
      stopped = true;
      if (timer) window.clearTimeout(timer);
      stream?.getTracks().forEach((t) => t.stop());
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  return (
    <div className="picker-result">
      <video
        ref={videoRef}
        playsInline
        muted
        style={{ width: "100%", borderRadius: 12, background: "#000", aspectRatio: "3 / 4", objectFit: "cover" }}
      />
      <div className="t-body">{hint}</div>
      <button type="button" className="btn btn-text" onClick={onCancel}>
        Cancel
      </button>
    </div>
  );
}
