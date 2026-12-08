"""All tunable constants: board, zones, SKUs, thresholds, marker ID plan.

Board is 120 x 75 cm, origin at the top-left corner marker.
Coordinates everywhere are board centimetres.
"""

# Board
BOARD_W_CM = 120.0
BOARD_H_CM = 75.0

# ArUco
ARUCO_DICT_NAME = "DICT_4X4_250"

# Marker ID plan
# 0-3 board corners (TL, TR, BR, BL); 10-12 trolleys T1-T3;
# 20-31 shelf-level markers; 100-249 cartons.
CORNER_MARKER_IDS = (0, 1, 2, 3)  # order: TL, TR, BR, BL
TROLLEY_MARKERS: dict[int, str] = {10: "T1", 11: "T2", 12: "T3"}
CARTON_ID_LO = 100
CARTON_ID_HI = 249

# Shelf-level markers: id -> (rack, level, "left"|"right").
# Levels numbered from the bottom (level 1 = floor shelf).
SHELF_MARKERS: dict[int, tuple[str, int, str]] = {
    20: ("RESERVE", 1, "left"),
    21: ("RESERVE", 1, "right"),
    22: ("RESERVE", 2, "left"),
    23: ("RESERVE", 2, "right"),
    24: ("RESERVE", 3, "left"),
    25: ("RESERVE", 3, "right"),
    26: ("FORWARD", 1, "left"),
    27: ("FORWARD", 1, "right"),
    28: ("FORWARD", 2, "left"),
    29: ("FORWARD", 2, "right"),
    30: ("FORWARD", 3, "left"),
    31: ("FORWARD", 3, "right"),
}

# Zones: x ranges in cm, full board depth.
ZONES: dict[str, tuple[float, float]] = {
    "RESERVE": (0.0, 24.0),
    "FORWARD": (24.0, 48.0),
    "AISLE": (48.0, 84.0),
    "STAGING": (84.0, 104.0),
    "DISPATCH": (104.0, 120.0),
}

# SKUs by carton ID range: (id_lo, id_hi, sku, rm_per_carton)
SKU_RANGES: list[tuple[int, int, str, float]] = [
    (100, 129, "MILO-24", 96.0),
    (130, 159, "DETTOL-12", 84.0),
    (160, 189, "MAGGI-30", 33.0),
    (190, 219, "COKE-24", 52.0),
    (220, 249, "PAMPERS-4", 180.0),
]

# Demo thresholds (tunable)
IDLE_AFTER_S = 20.0
LAST_SEEN_AMBER_S = 10.0
CARTON_ON_TROLLEY_RADIUS_CM = 8.0
MISSING_AFTER_S = 15.0
RUNOUT_ALERT_MIN = 15.0  # minutes
PICK_RATE_WINDOW_S = 600.0
CONF_MIN = 0.8
RESERVE_FLOOR = 2  # cartons per SKU per location
STALL_AFTER_S = 30.0
TASK_ETA_S = 90.0
COVER_MIN = 30.0  # strategy refills to 30 minutes of demand
TARGET_EMPTY_TROLLEYS: dict[str, int] = {"FORWARD": 1}
REORDER_LEAD_MIN = 60.0
SIM_FETCH_MIN = 3.0
SIM_MOVE_MIN = 5.0


def sku_of(marker_id: int) -> str | None:
    """SKU name for a carton marker id, else None."""
    for lo, hi, sku, _rm in SKU_RANGES:
        if lo <= marker_id <= hi:
            return sku
    return None


def rm_of(sku: str) -> float:
    """Unit value (RM per carton) for a SKU."""
    for _lo, _hi, s, rm in SKU_RANGES:
        if s == sku:
            return rm
    return 0.0
