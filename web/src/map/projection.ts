/* The one map projection (design 3.4). Isometric (tilted) by default:
     sx = (x - y) * 0.866 * s
     sy = (x + y) * 0.5  * s
   To switch the whole map to flat top-down, change ISO below to false —
   that is the one-line change the plan talks about (sx = x*s, sy = y*s). */

const ISO = true;
const ISO_X = 0.866; // cos 30°

/* Demo board size in cm (backend/app/config.py). */
export const BOARD_W_CM = 120;
export const BOARD_H_CM = 75;

export function project(x: number, y: number, s: number): { sx: number; sy: number } {
  if (ISO) {
    return { sx: (x - y) * ISO_X * s, sy: (x + y) * 0.5 * s };
  }
  return { sx: x * s, sy: y * s };
}

/* viewBox in projected units at s = 1: sx ranges about -65..104, sy 0..97.5. */
export const MAP_VIEWBOX = "-72 -10 184 114";

/* Board centre — fallback anchor for refs with no position (e.g. FLOOR). */
export function boardCentre(): { x: number; y: number } {
  return { x: BOARD_W_CM / 2, y: BOARD_H_CM / 2 };
}
