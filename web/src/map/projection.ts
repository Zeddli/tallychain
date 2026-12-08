/* The one map projection (design 3.4). Isometric (tilted) by default:
     sx = (x - y) * 0.866 * s
     sy = (x + y) * 0.5  * s
   To switch the whole map to flat top-down, change ISO below to false —
   that is the one-line change the plan talks about (sx = x*s, sy = y*s). */

const ISO = true;
const ISO_X = 0.866; // cos 30°

export function project(x: number, y: number, s: number): { sx: number; sy: number } {
  if (ISO) {
    return { sx: (x - y) * ISO_X * s, sy: (x + y) * 0.5 * s };
  }
  return { sx: x * s, sy: y * s };
}

/* viewBox in projected units at s = 1: sx ranges about -65..104, sy 0..97.5. */
export const MAP_VIEWBOX = "-72 -10 184 114";

export function zoneCentreX(zones: Record<string, [number, number]>, zone: string): number {
  const r = zones[zone];
  return r ? (r[0] + r[1]) / 2 : 60;
}

/* Racks sit at the top edge of their zones on the demo board. */
export const RACKS = [
  { name: "RESERVE", x0: 2, x1: 22, y0: 4, y1: 30 },
  { name: "FORWARD", x0: 26, x1: 46, y0: 4, y1: 30 },
] as const;
