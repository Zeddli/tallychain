"""Generate printable ArUco marker sheets as PNGs.

Usage: python -m vision.markers [out_dir]   (default out/markers)

Sheets:
- corners.png        IDs 0-3, 6 cm  (board corners TL, TR, BR, BL)
- trolleys.png       IDs 10-12, 4 cm (T1-T3)
- shelf_levels.png   IDs 20-31, 3 cm, labelled e.g. "FORWARD L2 left"
- cartons_top.png    IDs 100-249, 2.5 cm, SKU name printed under each
- cartons_front.png  same IDs again (one sheet for top faces, one for fronts)
"""

import sys
from pathlib import Path

import cv2
import numpy as np

from backend.app import config

PX_PER_CM = 40
MARGIN_PX = 24
LABEL_H_PX = 34
COLS = 5

CORNER_SIZES = {i: 6.0 for i in config.CORNER_MARKER_IDS}
TROLLEY_SIZES = {mid: 4.0 for mid in config.TROLLEY_MARKERS}
SHELF_SIZES = {mid: 3.0 for mid in config.SHELF_MARKERS}
CARTON_SIZES = {mid: 2.5 for mid in range(config.CARTON_ID_LO, config.CARTON_ID_HI + 1)}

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
    if marker_id in config.SHELF_MARKERS:
        rack, level, side = config.SHELF_MARKERS[marker_id]
        return f"{rack} L{level} {side}"
    sku = config.sku_of(marker_id)
    if sku is not None:
        return sku
    if marker_id in config.TROLLEY_MARKERS:
        return config.TROLLEY_MARKERS[marker_id]
    return f"corner {marker_id}"


def _cell(marker_id: int, size_cm: float) -> np.ndarray:
    """One labelled cell: marker + label strip underneath."""
    marker = _render(marker_id, size_cm)
    label = _label_for(marker_id)
    cell_w = max(marker.shape[1], 8 * len(label))
    cell = np.full((marker.shape[0] + LABEL_H_PX, cell_w), 255, dtype=np.uint8)
    x0 = (cell_w - marker.shape[1]) // 2
    cell[: marker.shape[0], x0 : x0 + marker.shape[1]] = marker
    cv2.putText(
        cell,
        label,
        (4, marker.shape[0] + LABEL_H_PX - 10),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.45,
        0,
        1,
        cv2.LINE_AA,
    )
    return cell


def _sheet(ids_with_size: dict[int, float], title: str) -> np.ndarray:
    cells = [_cell(mid, size) for mid, size in ids_with_size.items()]
    rows = (len(cells) + COLS - 1) // COLS
    cell_h = max(c.shape[0] for c in cells)
    cell_w = max(c.shape[1] for c in cells)
    sheet_w = COLS * cell_w + (COLS + 1) * MARGIN_PX
    sheet_h = rows * cell_h + (rows + 1) * MARGIN_PX + 2 * LABEL_H_PX
    sheet = np.full((sheet_h, sheet_w), 255, dtype=np.uint8)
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
    for i, cell in enumerate(cells):
        r, c = divmod(i, COLS)
        y = 2 * LABEL_H_PX + MARGIN_PX + r * (cell_h + MARGIN_PX)
        x = MARGIN_PX + c * (cell_w + MARGIN_PX)
        sheet[y : y + cell.shape[0], x : x + cell.shape[1]] = cell
    return sheet


def make_sheets(out_dir: str) -> list[str]:
    """Write marker sheet PNGs to out_dir and return their paths."""
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    sheets = {
        "corners.png": (CORNER_SIZES, "Board corners 0-3 (6 cm)"),
        "trolleys.png": (TROLLEY_SIZES, "Trolleys T1-T3 (4 cm)"),
        "shelf_levels.png": (SHELF_SIZES, "Shelf levels 20-31 (3 cm)"),
        "cartons_top.png": (CARTON_SIZES, "Cartons top faces (2.5 cm)"),
        "cartons_front.png": (CARTON_SIZES, "Cartons front faces (2.5 cm)"),
    }
    paths: list[str] = []
    for filename, (sizes, title) in sheets.items():
        img = _sheet(sizes, title)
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
