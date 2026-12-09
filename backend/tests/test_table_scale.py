"""Table mode: px -> cm from the known physical size of detected markers.

The floor plan is the overhead camera frame; origin is the frame's top-left
corner. No board, no corner markers required.
"""

from vision import scale


def dets(*items: tuple[int, float, float, float]) -> list[tuple[int, float, float, float]]:
    return [(mid, x, y, side) for mid, x, y, side in items]


def test_estimate_from_carton_marker_median():
    # carton markers are 1.0 cm; median side 22 px -> 22 px/cm
    assert scale.estimate_px_per_cm(
        dets((100, 10, 10, 20.0), (101, 40, 10, 22.0), (130, 70, 10, 24.0))
    ) == 22.0


def test_estimate_from_trolley_markers_when_no_cartons():
    # trolley markers are 1.8 cm; median side 36 px -> 36 / 1.8 = 20 px/cm
    assert scale.estimate_px_per_cm(dets((10, 10, 10, 36.0), (11, 40, 10, 36.0))) == 20.0


def test_estimate_prefers_carton_markers():
    v = scale.estimate_px_per_cm(dets((10, 0, 0, 36.0), (100, 5, 5, 20.0)))
    assert v == 20.0


def test_estimate_none_without_sized_markers():
    # corners and cartons of unknown size only
    assert scale.estimate_px_per_cm([]) is None


def test_pixel_scale_first_estimate_sets_value():
    s = scale.PixelScale()
    assert s.update(scale.estimate_px_per_cm(dets((100, 0, 0, 20.0)))) == 20.0
    assert s.px_per_cm == 20.0


def test_pixel_scale_smooths_with_ema():
    s = scale.PixelScale()
    s.update(20.0)
    v = s.update(30.0)
    assert v == (1 - scale.EMA_ALPHA) * 20.0 + scale.EMA_ALPHA * 30.0


def test_pixel_scale_keeps_last_good_value_on_none():
    s = scale.PixelScale()
    s.update(20.0)
    assert s.update(None) == 20.0  # no sized markers this frame


def test_pixel_scale_persists_value():
    s = scale.PixelScale(initial=18.0)
    assert s.px_per_cm == 18.0


def test_to_cm_maps_frame_pixels():
    s = scale.PixelScale(initial=20.0)
    assert s.to_cm((100.0, 50.0)) == (5.0, 2.5)


def test_floor_size_from_frame():
    s = scale.PixelScale(initial=16.0)
    w, h = s.floor_size(1920, 1080)
    assert (w, h) == (120.0, 67.5)
