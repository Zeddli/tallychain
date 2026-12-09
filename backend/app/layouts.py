"""The two table layouts the floor plan switches between.

The physical table is about 60 x 45 cm; RACK-A and RACK-B are ~14 cm wide
x 7 cm deep each. Layout 0 ("side"): the two racks side by side, touching,
against the back edge, with T1 parked in front of them in the middle.
Layout 1 ("aisle"): RACK-A at the back and RACK-B at the front, offset
sideways, with an aisle between them where the trolley drives; T1 parks in
the aisle.

POST /floor/regenerate cycles through this list and rebuilds the store's
floor plan and racks from it, so the dashboard can switch between the two
arrangements live.
"""

RACK_W_CM = 14.0
RACK_D_CM = 7.0
FLOOR_W_CM = 60.0
FLOOR_H_CM = 45.0

LAYOUTS: list[dict] = [
    {
        "name": "side",
        "floor": {"w": FLOOR_W_CM, "h": FLOOR_H_CM},
        # touching (A spans x 16-30, B spans x 30-44), against the back edge
        "racks": [
            {"id": "RACK-A", "x": 23.0, "y": 3.5, "w": RACK_W_CM, "h": RACK_D_CM},
            {"id": "RACK-B", "x": 37.0, "y": 3.5, "w": RACK_W_CM, "h": RACK_D_CM},
        ],
        "trolley_home": {"T1": (30.0, 14.0)},
    },
    {
        "name": "aisle",
        "floor": {"w": FLOOR_W_CM, "h": FLOOR_H_CM},
        # one behind the other, offset sideways; the aisle runs between them
        "racks": [
            {"id": "RACK-A", "x": 16.0, "y": 5.0, "w": RACK_W_CM, "h": RACK_D_CM},
            {"id": "RACK-B", "x": 44.0, "y": 40.0, "w": RACK_W_CM, "h": RACK_D_CM},
        ],
        "trolley_home": {"T1": (30.0, 22.0)},
    },
]


def get(index: int) -> dict:
    """Layout for an index (wraps around)."""
    return LAYOUTS[index % len(LAYOUTS)]
