"""Rack camera: shelf lines from level markers, carton -> (rack, level).

Shelf-level markers sit on the front edge of each shelf board, one at the
left end and one at the right end. A level is only used when both of its
markers are visible.
"""

from backend.app import config


def shelf_lines(
    detections: list[tuple[int, float, float]],
) -> list[tuple[str, int, float, float, float]]:
    """(marker_id, x, y) pixel detections -> (rack, level, x_left, x_right, y).

    y of the shelf edge is the mean y of the level's two markers; a level is
    skipped unless both its left and right markers are visible.
    """
    by_level: dict[tuple[str, int], dict[str, tuple[float, float]]] = {}
    for mid, x, y in detections:
        info = config.SHELF_MARKERS.get(mid)
        if info is None:
            continue
        rack, level, side = info
        by_level.setdefault((rack, level), {})[side] = (x, y)
    lines: list[tuple[str, int, float, float, float]] = []
    for (rack, level), sides in by_level.items():
        if "left" not in sides or "right" not in sides:
            continue
        (lx, ly), (rx, ry) = sides["left"], sides["right"]
        lines.append((rack, level, lx, rx, (ly + ry) / 2.0))
    return lines


def assign(
    px: tuple[float, float], lines: list[tuple[str, int, float, float, float]]
) -> tuple[str, int] | None:
    """Which (rack, level) a carton at pixel px sits on, None if none qualifies.

    Among lines whose x span contains px.x and whose edge is below the carton
    in the image (y grows downward, so line y > px.y), choose the smallest y.
    """
    x, y = px
    best: tuple[str, int] | None = None
    best_y = None
    for rack, level, x_left, x_right, edge_y in lines:
        if x_left <= x <= x_right and edge_y > y:
            if best_y is None or edge_y < best_y:
                best, best_y = (rack, level), edge_y
    return best
