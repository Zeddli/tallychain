from vision import rack_view

# One FORWARD rack: shelf-edge lines L1 y=800, L2 y=500, L3 y=200, x 100-400.
# Marker ids from config.SHELF_MARKERS: 26/27 = L1 left/right, 28/29 = L2, 30/31 = L3.
FULL_DETS = [
    (26, 100.0, 800.0),
    (27, 400.0, 800.0),
    (28, 100.0, 500.0),
    (29, 400.0, 500.0),
    (30, 100.0, 200.0),
    (31, 400.0, 200.0),
]


def test_shelf_lines_mean_y_and_x_span():
    lines = rack_view.shelf_lines(FULL_DETS)
    assert len(lines) == 3
    by_level = {level: (xl, xr, y) for _rack, level, xl, xr, y in lines}
    xl, xr, y = by_level[2]
    assert (xl, xr) == (100.0, 400.0)
    assert y == 500.0


def test_assign_middle_shelf():
    lines = rack_view.shelf_lines(FULL_DETS)
    assert rack_view.assign((250.0, 450.0), lines) == ("FORWARD", 2)


def test_assign_top_shelf():
    lines = rack_view.shelf_lines(FULL_DETS)
    assert rack_view.assign((250.0, 150.0), lines) == ("FORWARD", 3)


def test_assign_bottom_shelf():
    lines = rack_view.shelf_lines(FULL_DETS)
    assert rack_view.assign((250.0, 780.0), lines) == ("FORWARD", 1)


def test_assign_below_bottom_shelf_is_none():
    lines = rack_view.shelf_lines(FULL_DETS)
    assert rack_view.assign((250.0, 850.0), lines) is None


def test_assign_outside_x_span_is_none():
    lines = rack_view.shelf_lines(FULL_DETS)
    assert rack_view.assign((450.0, 450.0), lines) is None


def test_partial_level_skipped_carton_falls_to_next_line_below():
    # L2's right marker (29) is hidden: L2 must be skipped, so a carton
    # between L3 and L2 falls through to L1.
    dets = [d for d in FULL_DETS if d[0] != 29]
    lines = rack_view.shelf_lines(dets)
    assert len(lines) == 2
    assert rack_view.assign((250.0, 450.0), lines) == ("FORWARD", 1)


def test_assign_picks_nearest_line_below():
    lines = rack_view.shelf_lines(FULL_DETS)
    # just above the L2 edge -> L2, not L3
    assert rack_view.assign((250.0, 480.0), lines) == ("FORWARD", 2)


def test_empty_lines_is_none():
    assert rack_view.assign((250.0, 450.0), []) is None
