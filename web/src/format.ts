/* UI copy rules from the design file, section 8.
   Money: "RM 1,032". Time: relative under 1 hour, else clock time. */

export function fmtRM(v: number): string {
  return `RM ${Math.round(v).toLocaleString("en-US")}`;
}

export function ageSec(tsSec: number, nowMs: number): number {
  return Math.max(0, Math.round(nowMs / 1000 - tsSec));
}

export function relTime(tsSec: number, nowMs: number): string {
  const s = ageSec(tsSec, nowMs);
  if (s < 60) return `${s} s ago`;
  if (s < 3600) return `${Math.floor(s / 60)} min ago`;
  const d = new Date(tsSec * 1000);
  const hh = String(d.getHours()).padStart(2, "0");
  const mm = String(d.getMinutes()).padStart(2, "0");
  return `${hh}:${mm}`;
}

export function fmtSeconds(s: number): string {
  if (s < 90) return `${Math.round(s)} s`;
  return `${Math.floor(s / 60)} min`;
}

/* "Rack A · Level 2" — rack in words, level in words. */
export function fmtLocation(rackId: string, level?: number | null): string {
  return level != null ? `${fmtPlace(rackId)} · Level ${level}` : fmtPlace(rackId);
}

/* Backend ids to spoken words: "RACK-A" -> "Rack A", "FLOOR" -> "the floor". */
export function fmtPlace(ref: string): string {
  if (ref === "RACK-A") return "Rack A";
  if (ref === "RACK-B") return "Rack B";
  if (ref === "FLOOR") return "the floor";
  return ref;
}
