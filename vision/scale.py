"""Table mode: pixels -> cm without a board or corner markers.

The floor plan IS the overhead camera frame; the origin is the frame's
top-left corner. Scale comes from markers of known physical size:

    px_per_cm = median carton-marker side (px) / CARTON_MARKER_CM (1.0)
    or        = median trolley-marker side (px) / TROLLEY_MARKER_CM (1.8)

The estimate is smoothed with an EMA so single-frame noise does not make
the floor jump, and the last good value is persisted (calibration.json,
by the worker) so start-up has a scale before the first sized marker.
"""

import statistics

from backend.app import config

EMA_ALPHA = 0.2

Detection = tuple[int, float, float, float]  # (marker_id, cx, cy, side_px)


def estimate_px_per_cm(detections: list[Detection]) -> float | None:
    """px/cm from this frame's markers, None when no sized marker is seen.

    Carton markers win when present (many per frame, on the table plane);
    trolley markers are the fallback.
    """
    carton_sides = [
        side for mid, _x, _y, side in detections
        if config.CARTON_ID_LO <= mid <= config.CARTON_ID_HI
    ]
    if carton_sides:
        return statistics.median(carton_sides) / config.CARTON_MARKER_CM
    trolley_sides = [
        side for mid, _x, _y, side in detections if mid in config.TROLLEY_MARKERS
    ]
    if trolley_sides:
        return statistics.median(trolley_sides) / config.TROLLEY_MARKER_CM
    return None


class PixelScale:
    """EMA-smoothed px/cm with the last good value kept."""

    def __init__(self, initial: float | None = None) -> None:
        self.px_per_cm = initial

    def update(self, estimate: float | None) -> float | None:
        if estimate is None:
            return self.px_per_cm
        if self.px_per_cm is None:
            self.px_per_cm = estimate
        else:
            self.px_per_cm = (1 - EMA_ALPHA) * self.px_per_cm + EMA_ALPHA * estimate
        return self.px_per_cm

    def to_cm(self, px: tuple[float, float]) -> tuple[float, float]:
        """Frame pixels -> floor cm (origin: frame top-left)."""
        p = self.px_per_cm or 1.0
        return px[0] / p, px[1] / p

    def floor_size(self, frame_w: float, frame_h: float) -> tuple[float, float]:
        """Floor plan size in cm = frame size / px_per_cm."""
        p = self.px_per_cm or 1.0
        return frame_w / p, frame_h / p
