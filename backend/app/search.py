"""Where is SKU X? Rows for the search drawer and map highlights.

Trolley rows first (idle before moving), then rack rows per (rack, level).
Row shape: {"location", "qty", "x", "y", "kind": "trolley"|"rack"} — trolley
rows also carry "status", rack rows carry "level" and the rack position so
the UI can say "Rack A · Level 2" and highlight the rack on the map.
"""

from backend.app import config
from backend.app.models import CartonState, RackState, TrolleyState

_STATUS_ORDER = {"idle": 0, "moving": 1, "last_seen": 2}


def where(
    sku: str,
    trolleys: dict[str, TrolleyState],
    cartons: dict[int, CartonState],
    racks: dict[str, RackState] | None = None,
) -> list[dict]:
    rows: list[dict] = []
    racks = racks or {}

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

    rack_counts: dict[tuple[str, int | None], int] = {}
    for c in cartons.values():
        if c.missing or c.sku != sku:
            continue
        if c.location in trolleys or c.location not in config.RACK_IDS:
            continue
        key = (c.location, c.level)
        rack_counts[key] = rack_counts.get(key, 0) + 1
    for (rack, level), qty in sorted(rack_counts.items()):
        r = racks.get(rack)
        if r is not None:
            x, y = r.x, r.y
        else:
            x, y = config.RACK_DEFAULTS.get(rack, (config.BOARD_W_CM / 2, config.BOARD_H_CM / 2))
        rows.append(
            {
                "location": rack,
                "qty": qty,
                "x": x,
                "y": y,
                "kind": "rack",
                "level": level,
            }
        )
    return rows
