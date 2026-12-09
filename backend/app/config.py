"""All tunable constants: table, racks, SKUs, thresholds, marker ID plan.

Table setup (no board, no corner markers): the floor plan IS the overhead
camera frame. Pixels become cm through the known physical size of the
markers (CARTON_MARKER_CM / TROLLEY_MARKER_CM, see vision/scale.py);
the floor size is exposed in /state as "floor" {"w","h"}.

There are no zones. The floor plan is the racks and open table:
- RACK-A ("Rack A") is the pick face; the load cell sits here.
- RACK-B ("Rack B") is the reserve rack.
Rack positions come from calibration (POST /calibration/racks, the /setup
page) and fall back to RACK_DEFAULTS until calibrated.
"""

# Board/floor fallback size in cm until the overhead camera reports the
# real frame size via POST /floor (frame px / px_per_cm).
BOARD_W_CM = 120.0
BOARD_H_CM = 75.0

# ArUco
ARUCO_DICT_NAME = "DICT_4X4_250"

# Marker physical sizes (cm), table setup: cartons carry a 1 cm marker on
# the top face and one on the front face; trolleys carry a 1.8 cm marker.
CARTON_MARKER_CM = 1.0
TROLLEY_MARKER_CM = 1.8

# Marker ID plan
# 0-3 board corners (TL, TR, BR, BL); 10-12 trolleys T1-T3;
# 20-31 shelf-level markers; 100-249 cartons.
CORNER_MARKER_IDS = (0, 1, 2, 3)  # order: TL, TR, BR, BL
TROLLEY_MARKERS: dict[int, str] = {10: "T1", 11: "T2", 12: "T3"}
CARTON_ID_LO = 100
CARTON_ID_HI = 249

# Rack ids and the names used in alert text and UI copy.
RACK_A = "RACK-A"
RACK_B = "RACK-B"
RACK_DISPLAY: dict[str, str] = {RACK_A: "Rack A", RACK_B: "Rack B"}
RACK_IDS = (RACK_A, RACK_B)

# Shelf-level markers (optional fallback): id -> (rack, level, "left"|"right").
# Levels numbered from the bottom (level 1 = floor shelf).
# Rack A (pick face): ids 26-31; Rack B (reserve): ids 20-25.
# Used only when the rack camera sees them and no calibrated shelf lines
# exist for the rack (see /setup "Rack camera" tab).
SHELF_MARKERS: dict[int, tuple[str, int, str]] = {
    20: (RACK_B, 1, "left"),
    21: (RACK_B, 1, "right"),
    22: (RACK_B, 2, "left"),
    23: (RACK_B, 2, "right"),
    24: (RACK_B, 3, "left"),
    25: (RACK_B, 3, "right"),
    26: (RACK_A, 1, "left"),
    27: (RACK_A, 1, "right"),
    28: (RACK_A, 2, "left"),
    29: (RACK_A, 2, "right"),
    30: (RACK_A, 3, "left"),
    31: (RACK_A, 3, "right"),
}

# Racks: default floor position (x, y centre in cm) used until racks are
# calibrated via POST /calibration/racks (the /setup page).
RACK_LEVELS = 4
RACK_DEFAULTS: dict[str, tuple[float, float]] = {
    RACK_A: (44.0, 12.0),
    RACK_B: (12.0, 12.0),
}

# SKUs by carton ID range: (id_lo, id_hi, sku, rm_per_carton)
SKU_RANGES: list[tuple[int, int, str, float]] = [
    (100, 129, "MILO-24", 96.0),
    (130, 159, "NESCAFE-12", 84.0),
    (160, 189, "MAGGI-30", 33.0),
    (190, 219, "DUTCHLADY-6", 90.0),
    (220, 249, "PAMPERS-4", 180.0),
]

# Grams in one demo carton, as measured on the day with the scale_test
# sketch ('c<grams>' calibration). The load-cell count is
# grams // CARTON_GRAMS[sku] and floors visible_counts["RACK-A"].
CARTON_GRAMS: dict[str, int] = {
    "MILO-24": 100,
    "NESCAFE-12": 100,
    "MAGGI-30": 100,
    "DUTCHLADY-6": 100,
    "PAMPERS-4": 100,
}

# Reserve floor per SKU (cartons a rack should never go below). SKUs not
# listed use RESERVE_FLOOR. The pick face MILO-24 floor of 3 drives the
# demo shortage: the seed opens Rack A AT 3, and one MILO scanned off it
# drops the count below the floor.
RESERVE_FLOORS: dict[str, int] = {"MILO-24": 3}

# Demo thresholds (tunable)
IDLE_AFTER_S = 20.0
LAST_SEEN_AMBER_S = 10.0

# Demo mode: cartons change location ONLY through a phone scan (POST /scan
# and /scan/photo). When False, camera observations refresh last_seen but
# never move a carton, and missing-carton detection stays off (a moved
# carton would otherwise look vanished).
CARTON_MOVES_FROM_CAMERA = False

# Seed a believable opening inventory at startup (Store.seed_inventory):
# the pick face LOW on MILO-24, the reserve rack holding the rest. Camera-
# driven tests turn this off to control the exact carton set.
SEED_DEMO_INVENTORY = True

CARTON_ON_TROLLEY_RADIUS_CM = 8.0
RACK_RADIUS_CM = 10.0  # cctv: a carton this close to a rack position is on it
MISSING_AFTER_S = 15.0
RUNOUT_ALERT_MIN = 15.0  # minutes
PICK_RATE_WINDOW_S = 600.0
CONF_MIN = 0.8
RESERVE_FLOOR = 2  # cartons per SKU Rack B never goes below
STALL_AFTER_S = 30.0
NEAR_RACK_CM = 30.0
# an idle empty trolley this close to Rack A counts as already in place
EMPTY_TROLLEY_NEAR_CM = 60.0  # "near Rack A" naming in alert text
TASK_ETA_S = 90.0
COVER_MIN = 30.0  # strategy refills to 30 minutes of demand
TARGET_EMPTY_TROLLEYS_NEAR_RACK_A = 1  # idle empty trolleys within NEAR_RACK_CM
REORDER_LEAD_MIN = 60.0
# what-if model trip times (minutes): a pick round trip and a replenishment
# trip. Calibrated so the baseline floor (1 trolley, 30 picks/h) runs busy
# but not saturated: wait in the tens of seconds, utilisation ~70%.
SIM_FETCH_MIN = 2.0
SIM_MOVE_MIN = 1.3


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


def reserve_floor_of(sku: str) -> int:
    """Reserve floor (cartons) for a SKU; RESERVE_FLOOR when not listed."""
    return RESERVE_FLOORS.get(sku, RESERVE_FLOOR)


def rack_display(rack_id: str) -> str:
    """"Rack A" for "RACK-A"; "Rack C" for "RACK-C"; raw id otherwise."""
    display = RACK_DISPLAY.get(rack_id)
    if display:
        return display
    if rack_id.startswith("RACK-") and len(rack_id) == 6 and rack_id[5:].isalpha():
        return f"Rack {rack_id[5:].upper()}"
    return rack_id
