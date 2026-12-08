from backend.app.config import SKU_RANGES, sku_of
from backend.app.zones import zone_of


def test_zone_reserve():
    assert zone_of(10, 30) == "RESERVE"


def test_zone_boundary_left_inclusive():
    assert zone_of(24, 30) == "FORWARD"


def test_zone_dispatch():
    assert zone_of(119.9, 74) == "DISPATCH"


def test_zone_off_board_x():
    assert zone_of(130, 10) is None


def test_zone_off_board_y():
    assert zone_of(50, -1) is None


def test_sku_milo():
    assert sku_of(100) == "MILO-24"


def test_sku_pampers():
    assert sku_of(249) == "PAMPERS-4"


def test_sku_none_for_trolley_marker():
    assert sku_of(11) is None


def test_sku_ranges_cover_all_carton_ids():
    # 100-249 contiguous, 5 SKUs
    assert len(SKU_RANGES) == 5
    assert SKU_RANGES[0][0] == 100 and SKU_RANGES[-1][1] == 249
