"""Fetch -> move -> reorder recommendation ladder.

1. Idle trolleys holding the SKU in RESERVE, FORWARD or AISLE only, largest
   first -> fetch. Trolleys in STAGING or DISPATCH hold packed customer
   orders and are never raided.
2. RESERVE amount above RESERVE_FLOOR -> move (Review Focus 5: a donor is
   never taken below the floor).
3. Remainder -> reorder from the supplier.
Stops when the shortfall is covered.
"""

import math

from backend.app import config
from backend.app.models import Task, TrolleyState

RAIDABLE_ZONES = {"RESERVE", "FORWARD", "AISLE"}


def recommend(
    sku: str,
    shortfall: int,
    target: str,
    trolleys: dict[str, TrolleyState],
    stock_by_zone: dict[str, int],
) -> list[Task]:
    tasks: list[Task] = []
    remaining = shortfall

    donors = [
        t
        for t in trolleys.values()
        if t.status == "idle"
        and t.zone in RAIDABLE_ZONES
        and t.contents.get(sku, 0) > 0
    ]
    donors.sort(key=lambda t: t.contents.get(sku, 0), reverse=True)
    for t in donors:
        if remaining <= 0:
            break
        qty = min(t.contents.get(sku, 0), remaining)
        tasks.append(
            Task(
                id=f"fetch:{sku}:{t.id}->{target}",
                ts=0.0,
                kind="fetch",
                sku=sku,
                qty=qty,
                src=t.id,
                dst=target,
            )
        )
        remaining -= qty

    reserve = stock_by_zone.get("RESERVE", 0)
    available = max(0, reserve - config.RESERVE_FLOOR)
    if remaining > 0 and available > 0:
        qty = min(available, remaining)
        tasks.append(
            Task(
                id=f"move:{sku}:RESERVE->{target}",
                ts=0.0,
                kind="move",
                sku=sku,
                qty=qty,
                src="RESERVE",
                dst=target,
            )
        )
        remaining -= qty

    if remaining > 0:
        tasks.append(
            Task(
                id=f"reorder:{sku}:SUPPLIER->{target}",
                ts=0.0,
                kind="reorder",
                sku=sku,
                qty=remaining,
                src="SUPPLIER",
                dst=target,
            )
        )
    return tasks


def shortfall_for(rate: float, stock: int) -> int:
    """Cartons needed to reach COVER_MIN minutes of demand."""
    return max(0, math.ceil(rate * config.COVER_MIN) - stock)
