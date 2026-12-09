"""Generate printable ArUco marker sheets as PNGs, exact physical size.

Usage: python -m vision.markers [out_dir]   (default out/markers)

All sheets are A4 portrait at 300 dpi (2480 x 3508 px) — print at 100% /
"actual size" (never "fit to page") so 1 printed cm = 1 real cm.

Sheets:
- cartons_top.png    IDs 100-249, 1.0 cm (top faces)
- cartons_front.png  IDs 100-249, 1.0 cm (front faces — two copies of
                     every carton marker: one for the top, one for the front)
- trolleys.png       IDs 10-12,  1.8 cm (T1-T3)
- corners.png        IDs 0-3,    6.0 cm (optional: board homography mode)

Every marker sits in a cell with a 3 mm white gap, a thin grey cut line
around it and a tiny ID label underneath.
"""

import sys
from pathlib import Path

import cv2
import numpy as np

from backend.app import config

DPI = 300
PX_PER_CM = DPI / 2.54  # 118.11 px per cm
A4_W_PX = int(round(21.0 * PX_PER_CM))  # 2480
A4_H_PX = int(round(29.7 * PX_PER_CM))  # 3508
GAP_CM = 0.3  # white gap between the marker and its cut line
LABEL_H_PX = 34
MARGIN_PX = 80
CUT_GREY = 180

CARTON_MARKER_CM = 1.0
TROLLEY_MARKER_CM = 1.8
CORNER_MARKER_CM = 6.0

SHEETS: list[tuple[str, list[int], float, str]] = [
    ("cartons_top.png", list(range(config.CARTON_ID_LO, config.CARTON_ID_HI + 1)), CARTON_MARKER_CM, "Carton markers, top faces, 1 cm (print at 100%)"),
    ("cartons_front.png", list(range(config.CARTON_ID_LO, config.CARTON_ID_HI + 1)), CARTON_MARKER_CM, "Carton markers, front faces, 1 cm (print at 100%)"),
    ("trolleys.png", list(config.TROLLEY_MARKERS), TROLLEY_MARKER_CM, "Trolley markers T1-T3, 1.8 cm (print at 100%)"),
    ("corners.png", list(config.CORNER_MARKER_IDS), CORNER_MARKER_CM, "Corner markers 0-3, 6 cm (optional board mode)"),
]

_DICTIONARY = None


def _dictionary():
    global _DICTIONARY
    if _DICTIONARY is None:
        _DICTIONARY = cv2.aruco.getPredefinedDictionary(cv2.aruco.DICT_4X4_250)
    return _DICTIONARY


def _render(marker_id: int, size_cm: float) -> np.ndarray:
    side = int(round(size_cm * PX_PER_CM))
    return cv2.aruco.generateImageMarker(_dictionary(), marker_id, side)


def _label_for(marker_id: int) -> str:
    if marker_id in config.TROLLEY_MARKERS:
        return config.TROLLEY_MARKERS[marker_id]
    return str(marker_id)


def _cell(marker_id: int, size_cm: float) -> np.ndarray:
    """Marker + white gap + grey cut line + tiny ID label underneath."""
    marker = _render(marker_id, size_cm)
    gap = int(round(GAP_CM * PX_PER_CM))
    cell_w = marker.shape[1] + 2 * gap
    cell_h = marker.shape[0] + 2 * gap + LABEL_H_PX
    cell = np.full((cell_h, cell_w), 255, dtype=np.uint8)
    gx0, gy0 = gap, gap
    cell[gy0 : gy0 + marker.shape[0], gx0 : gx0 + marker.shape[1]] = marker
    # thin grey cut line around the marker (outside the white gap)
    cv2.rectangle(cell, (0, 0), (cell_w - 1, cell_h - LABEL_H_PX - 1), CUT_GREY, 1)
    label = _label_for(marker_id)
    scale = 0.42 if len(label) <= 4 else 0.34
    cv2.putText(
        cell,
        label,
        (gap, cell_h - 8),
        cv2.FONT_HERSHEY_SIMPLEX,
        scale,
        0,
        1,
        cv2.LINE_AA,
    )
    return cell


def _sheet(ids: list[int], size_cm: float, title: str) -> np.ndarray:
    cells = [_cell(mid, size_cm) for mid in ids]
    cell_w = max(c.shape[1] for c in cells)
    cell_h = max(c.shape[0] for c in cells)
    cols = (A4_W_PX - 2 * MARGIN_PX) // cell_w
    rows = (A4_H_PX - 2 * MARGIN_PX - 2 * LABEL_H_PX) // cell_h
    if cols * rows < len(cells):
        raise ValueError(f"{len(cells)} cells do not fit one A4 sheet ({cols}x{rows})")
    sheet = np.full((A4_H_PX, A4_W_PX), 255, dtype=np.uint8)
    cv2.putText(
        sheet,
        title,
        (MARGIN_PX, LABEL_H_PX),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.8,
        0,
        2,
        cv2.LINE_AA,
    )
    cv2.putText(
        sheet,
        "print at 100% / actual size",
        (MARGIN_PX, 2 * LABEL_H_PX),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.6,
        120,
        1,
        cv2.LINE_AA,
    )
    for i, cell in enumerate(cells):
        r, c = divmod(i, cols)
        y = 2 * LABEL_H_PX + MARGIN_PX + r * cell_h
        x = MARGIN_PX + c * cell_w
        # centre the cell inside its grid box
        oy = (cell_h - cell.shape[0]) // 2
        ox = (cell_w - cell.shape[1]) // 2
        sheet[y + oy : y + oy + cell.shape[0], x + ox : x + ox + cell.shape[1]] = cell
    return sheet


def make_sheets(out_dir: str) -> list[str]:
    """Write marker sheet PNGs to out_dir and return their paths."""
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    paths: list[str] = []
    for filename, ids, size_cm, title in SHEETS:
        img = _sheet(ids, size_cm, title)
        path = out / filename
        cv2.imwrite(str(path), img)
        paths.append(str(path))
    return paths


def main(argv: list[str]) -> int:
    out_dir = argv[1] if len(argv) > 1 else "out/markers"
    for p in make_sheets(out_dir):
        print(p)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
