/* Live camera panel: the backend's MJPEG relay of the overhead camera.
   Shows a red LIVE dot once frames arrive; on error shows "Offline" and
   retries the stream every 3 s. */

import { useEffect, useState } from "react";
import { API_BASE } from "../api";

export default function LiveCamera() {
  const [ok, setOk] = useState<boolean | null>(null); // null = connecting
  const [attempt, setAttempt] = useState(0);

  // offline: retry the stream every 3 s
  useEffect(() => {
    if (ok !== false) return;
    const t = window.setTimeout(() => {
      setOk(null);
      setAttempt((a) => a + 1);
    }, 3000);
    return () => window.clearTimeout(t);
  }, [ok]);

  return (
    <div className="card live-camera">
      <div className="live-camera-head">
        <span className={`live-dot ${ok === true ? "on" : ""}`} aria-hidden="true" />
        Live camera
        {ok === false && <span className="live-camera-state">Offline</span>}
      </div>
      <div className="live-camera-stage">
        {ok === false && <div className="live-camera-offline">Offline — retrying…</div>}
        <img
          key={attempt}
          src={`${API_BASE}/camera/stream?cam=overhead`}
          alt="Overhead camera, live"
          onLoad={() => setOk(true)}
          onError={() => setOk(false)}
          style={ok === false ? { display: "none" } : undefined}
        />
      </div>
    </div>
  );
}
