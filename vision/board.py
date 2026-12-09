"""Pixels -> board cm via the four corner markers (IDs 0-3).

OPTIONAL legacy mode: on the plain table setup no corners are used and
vision/scale.py maps pixels to floor cm from marker sizes. This module is
only exercised when all four corner markers are seen.
Corner order everywhere: TL, TR, BR, BL, mapped to
(0,0), (120,0), (120,75), (0,75) board cm.
"""

import cv2
import numpy as np

from backend.app.config import BOARD_H_CM, BOARD_W_CM, CORNER_MARKER_IDS

_CORNER_IDS = tuple(CORNER_MARKER_IDS)
_BOARD_PTS = np.array(
    [
        [0.0, 0.0],
        [BOARD_W_CM, 0.0],
        [BOARD_W_CM, BOARD_H_CM],
        [0.0, BOARD_H_CM],
    ],
    dtype=np.float32,
)


def fit_homography(corners_px: dict[int, tuple[float, float]]) -> np.ndarray | None:
    """Homography from the 4 corner markers; None unless all of IDs 0-3 present."""
    if any(cid not in corners_px for cid in _CORNER_IDS):
        return None
    src = np.array([corners_px[cid] for cid in _CORNER_IDS], dtype=np.float32)
    return cv2.getPerspectiveTransform(src, _BOARD_PTS)


def to_board(H: np.ndarray, px: tuple[float, float]) -> tuple[float, float]:
    """Map one pixel position to board cm."""
    p = np.array([[[px[0], px[1]]]], dtype=np.float32)
    q = cv2.perspectiveTransform(p, H)
    return float(q[0, 0, 0]), float(q[0, 0, 1])


def dedupe(detections: list[tuple[int, float, float]]) -> list[tuple[int, float, float]]:
    """One entry per marker id, at the mean position of its detections.

    Handles the same marker seen twice in one frame (reflection, duplicate
    print): count it once, at the mean position.
    """
    by_id: dict[int, list[tuple[float, float]]] = {}
    for mid, x, y in detections:
        by_id.setdefault(mid, []).append((x, y))
    out: list[tuple[int, float, float]] = []
    for mid, pts in by_id.items():
        xs = [p[0] for p in pts]
        ys = [p[1] for p in pts]
        out.append((mid, sum(xs) / len(xs), sum(ys) / len(ys)))
    return out
