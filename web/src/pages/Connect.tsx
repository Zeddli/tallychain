/* /connect — phone setup (design section 7): two locally rendered QR codes
   (Runner, Picker), the URL printed underneath, three numbered steps, and a
   "Back to Live" link. The `qrcode` package renders locally — no online QR
   service, the venue Wi-Fi may be down. */

import { useEffect, useState } from "react";
import QRCode from "qrcode";
import { ChevronLeft } from "lucide-react";

const PHONE_PORT = 5173; // vite dev server

function phoneUrl(path: string): string {
  return `http://${window.location.hostname}:${PHONE_PORT}${path}`;
}

export default function Connect() {
  const [qrRunner, setQrRunner] = useState<string | null>(null);
  const [qrPicker, setQrPicker] = useState<string | null>(null);
  const [qrScan, setQrScan] = useState<string | null>(null);
  const runnerUrl = phoneUrl("/runner");
  const pickerUrl = phoneUrl("/picker");
  const scanUrl = phoneUrl("/scan");

  useEffect(() => {
    QRCode.toDataURL(runnerUrl, { width: 220, margin: 1 })
      .then(setQrRunner)
      .catch(() => setQrRunner(null));
    QRCode.toDataURL(pickerUrl, { width: 220, margin: 1 })
      .then(setQrPicker)
      .catch(() => setQrPicker(null));
    QRCode.toDataURL(scanUrl, { width: 220, margin: 1 })
      .then(setQrScan)
      .catch(() => setQrScan(null));
  }, [runnerUrl, pickerUrl, scanUrl]);

  return (
    <div className="phone-page connect-page">
      <button type="button" className="btn btn-text picker-back" onClick={() => window.history.back()}>
        <ChevronLeft size={20} /> Back to Live
      </button>
      <h1 className="t-title">Connect the phones</h1>
      <div className="connect-cards">
        <div className="card connect-card">
          <span className="t-label">Runner</span>
          {qrRunner !== null ? (
            <img src={qrRunner} alt="QR code for the runner app" width={220} height={220} />
          ) : (
            <div className="t-body" style={{ color: "var(--ink-muted)" }}>
              QR unavailable
            </div>
          )}
          <span className="t-small" style={{ wordBreak: "break-all" }}>
            {runnerUrl}
          </span>
        </div>
        <div className="card connect-card">
          <span className="t-label">Picker</span>
          {qrPicker !== null ? (
            <img src={qrPicker} alt="QR code for the picker app" width={220} height={220} />
          ) : (
            <div className="t-body" style={{ color: "var(--ink-muted)" }}>
              QR unavailable
            </div>
          )}
          <span className="t-small" style={{ wordBreak: "break-all" }}>
            {pickerUrl}
          </span>
        </div>
        <div className="card connect-card">
          <span className="t-label">Scan</span>
          {qrScan !== null ? (
            <img src={qrScan} alt="QR code for the scan app" width={220} height={220} />
          ) : (
            <div className="t-body" style={{ color: "var(--ink-muted)" }}>
              QR unavailable
            </div>
          )}
          <span className="t-small" style={{ wordBreak: "break-all" }}>
            {scanUrl}
          </span>
        </div>
      </div>
      <ol className="connect-steps t-body">
        <li>Join the same Wi-Fi.</li>
        <li>Scan the code.</li>
        <li>Tap ⋮ → Add to Home screen.</li>
      </ol>
    </div>
  );
}
