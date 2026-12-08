"""Zone lookup for board coordinates (cm, origin top-left)."""

from backend.app.config import BOARD_H_CM, BOARD_W_CM, ZONES


def zone_of(x: float, y: float) -> str | None:
    """Zone name for a board position, None off-board.

    X ranges are left-inclusive; the board edge x == BOARD_W_CM counts as
    the last zone (DISPATCH).
    """
    if x < 0 or x > BOARD_W_CM or y < 0 or y > BOARD_H_CM:
        return None
    for name, (x_min, x_max) in ZONES.items():
        if x_min <= x < x_max:
            return name
    if x == BOARD_W_CM:
        return next(reversed(ZONES))
    return None
