"""Where is SKU X? Rows for the search drawer and map highlights.

Trolley rows first (idle before moving), then zone rows per (zone, level).
Row shape: {"location", "qty", "x", "y", "kind": "trolley"|"zone"} — trolley
rows also carry "status", zone rows carry "level" so the UI can say
"FORWARD · Level 2".
"""

import math

from backend.app import config
from backend.app.models import CartonState, TrolleyState

_STATUS_ORDER = {"idle": 0, "moving": 1, "last_seen": 2}


def where(
    sku: str,
    trolleys: dict[str, TrolleyState],
    cartons: dict[int, CartonState],
) -> list[dict]:
    rows: list[dict] = []

    trolley_rows = [
        {
            "location": t.id,
            "qty": t.contents.get(sku, 0),
            "x": t.x,
            "y": t.y,
            "kind": "trolley",
            "status": t.status,
        }
        for t in trolleys.values()
        if t.contents.get(sku, 0) > 0
    ]
    trolley_rows.sort(key=lambda r: _STATUS_ORDER.get(r["status"], 3))
    rows.extend(trolley_rows)

    zone_counts: dict[tuple[str, int | None], int] = {}
    for c in cartons.values():
        if c.missing or c.sku != sku:
            continue
        if c.location in trolleys or c.location not in config.ZONES:
            continue
        key = (c.location, c.level)
        zone_counts[key] = zone_counts.get(key, 0) + 1
    for (zone, level), qty in sorted(zone_counts.items()):
        x_min, x_max = config.ZONES[zone]
        rows.append(
            {
                "location": zone,
                "qty": qty,
                "x": (x_min + x_max) / 2.0,
                "y": config.BOARD_H_CM / 2.0,
                "kind": "zone",
                "level": level,
            }
        )
    return rows
