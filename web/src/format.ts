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

/* "FORWARD · Level 2" — zone uppercase, level in words. */
export function fmtLocation(zone: string, level?: number | null): string {
  return level != null ? `${zone} · Level ${level}` : zone;
}
