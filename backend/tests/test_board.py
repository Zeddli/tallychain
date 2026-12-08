import pytest

from vision import board

CORNERS = {
    0: (100.0, 100.0),  # TL
    1: (1300.0, 100.0),  # TR
    2: (1300.0, 850.0),  # BR
    3: (100.0, 850.0),  # BL
}


def test_fit_homography_centre_maps_to_board_centre():
    H = board.fit_homography(CORNERS)
    assert H is not None
    x, y = board.to_board(H, (700, 475))
    assert abs(x - 60.0) <= 0.5
    assert abs(y - 37.5) <= 0.5


def test_fit_homography_missing_corner_returns_none():
    partial = {k: v for k, v in CORNERS.items() if k != 2}
    assert board.fit_homography(partial) is None


def test_fit_homography_all_four_required():
    assert board.fit_homography({}) is None


def test_dedupe_means_duplicate_positions():
    assert board.dedupe([(10, 1.0, 1.0), (10, 3.0, 3.0), (11, 5.0, 5.0)]) == [
        (10, 2.0, 2.0),
        (11, 5.0, 5.0),
    ]


def test_dedupe_preserves_first_seen_order():
    out = board.dedupe([(11, 5.0, 5.0), (10, 1.0, 1.0), (10, 3.0, 3.0)])
    assert [mid for mid, _x, _y in out] == [11, 10]
