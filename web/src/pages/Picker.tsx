/* /picker — count a handover with one photo (design section 6).
   Flow: choose place -> take photo -> count -> match / mismatch.
   The photo is uploaded to the laptop backend over the LAN (no in-browser
   marker decoding); the backend counts markers and stores only the SHA-256. */

import { useRef, useState } from "react";
import { Check, ChevronLeft, EyeOff } from "lucide-react";
import { API_BASE } from "../api";
import { fmtPlace } from "../format";

interface Result {
  count: number;
  camera_count: number;
  match: boolean;
}

/* Handover points: the two racks and the three trolleys. */
const PLACES = ["RACK-A", "RACK-B", "T1", "T2", "T3"];

export default function Picker() {
  const [location, setLocation] = useState<string | null>(null);
  const [file, setFile] = useState<File | null>(null);
  const [previewUrl, setPreviewUrl] = useState<string | null>(null);
  const [result, setResult] = useState<Result | null>(null);
  const [counting, setCounting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const inputRef = useRef<HTMLInputElement>(null);

  function choosePlace(place: string) {
    setLocation(place);
    setFile(null);
    setPreviewUrl(null);
    setResult(null);
    setError(null);
  }

  function onFilePicked(f: File | null) {
    setFile(f);
    setResult(null);
    setError(null);
    if (previewUrl !== null) URL.revokeObjectURL(previewUrl);
    setPreviewUrl(f === null ? null : URL.createObjectURL(f));
  }

  async function countCartons() {
    if (file === null || location === null) return;
    setCounting(true);
    setError(null);
    try {
      const body = new FormData();
      body.append("location", location);
      body.append("photo", file);
      const res = await fetch(`${API_BASE}/handovers`, { method: "POST", body });
      if (!res.ok) throw new Error(String(res.status));
      setResult((await res.json()) as Result);
    } catch {
      setError("Could not reach the warehouse laptop. Try again.");
    } finally {
      setCounting(false);
    }
  }

  const step = result !== null ? "result" : location === null ? "place" : "photo";

  if (step === "place") {
    return (
      <div className="phone-page">
        <div className="picker-places">
          <h1 className="t-title">Where are you?</h1>
          {PLACES.map((place) => (
            <button key={place} type="button" className="place-tile" onClick={() => choosePlace(place)}>
              {fmtPlace(place)}
            </button>
          ))}
        </div>
      </div>
    );
  }

  if (step === "photo") {
    return (
      <div className="phone-page">
        <div className="picker-photo">
          <button type="button" className="btn btn-text picker-back" onClick={() => setLocation(null)}>
            <ChevronLeft size={20} /> Back
          </button>
          <p className="t-body">
            Take a photo of everything on {location !== null ? fmtPlace(location) : "…"}.
          </p>
          {previewUrl !== null && (
            <img className="picker-preview" src={previewUrl} alt="Handover photo preview" />
          )}
          <input
            ref={inputRef}
            type="file"
            accept="image/*"
            capture="environment"
            hidden
            onChange={(e) => onFilePicked(e.target.files?.[0] ?? null)}
          />
          <div className="runner-actions">
            {previewUrl === null ? (
              <button
                type="button"
                className="btn btn-primary phone-primary"
                onClick={() => inputRef.current?.click()}
              >
                Take photo
              </button>
            ) : (
              <>
                <button
                  type="button"
                  className="btn btn-primary phone-primary"
                  disabled={counting}
                  onClick={countCartons}
                >
                  {counting ? "Counting…" : "Count cartons"}
                </button>
                <button
                  type="button"
                  className="btn btn-secondary phone-secondary"
                  onClick={() => inputRef.current?.click()}
                >
                  Take photo again
                </button>
              </>
            )}
            {error !== null && (
              <div className="t-body" style={{ color: "var(--danger)" }}>
                {error}
              </div>
            )}
          </div>
          <div className="t-small" style={{ color: "var(--ink-muted)" }}>
            Photo stays on the warehouse laptop. Only a fingerprint is stored.
          </div>
        </div>
      </div>
    );
  }

  return (
    <div className="phone-page">
      <div className="picker-result">
        {result!.match ? (
          <>
            <Check size={64} color="var(--ok)" />
            <span className="t-title">
              {result!.count} carton{result!.count === 1 ? "" : "s"}. Matches the camera.
            </span>
          </>
        ) : (
          <>
            <EyeOff size={64} color="var(--warn)" />
            <span className="t-title">
              Photo shows {result!.count}, camera shows {result!.camera_count}.
            </span>
            <span className="t-body" style={{ color: "var(--ink-muted)" }}>
              Supervisor has been told.
            </span>
          </>
        )}
        <button
          type="button"
          className="btn btn-primary phone-primary"
          onClick={() => setLocation(null)}
        >
          Next handover
        </button>
      </div>
    </div>
  );
}
