"""Fetch -> move -> reorder recommendation ladder.

1. Idle trolleys holding the SKU, any position, largest first -> fetch.
   A moving trolley is never raided.
2. RACK-B amount above RESERVE_FLOOR -> move (Review Focus 5: a donor is
   never taken below the floor).
3. Remainder -> reorder from the supplier.
Stops when the shortfall is covered.
"""

import math

from backend.app import config
from backend.app.models import Task, TrolleyState


def recommend(
    sku: str,
    shortfall: int,
    target: str,
    trolleys: dict[str, TrolleyState],
    stock_by_rack: dict[str, int],
) -> list[Task]:
    """stock_by_rack: rack id -> cartons of `sku` parked on that rack."""
    tasks: list[Task] = []
    remaining = shortfall

    donors = [
        t
        for t in trolleys.values()
        if t.status == "idle" and t.contents.get(sku, 0) > 0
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

    reserve = stock_by_rack.get(config.RACK_B, 0)
    available = max(0, reserve - config.RESERVE_FLOOR)
    if remaining > 0 and available > 0:
        qty = min(available, remaining)
        tasks.append(
            Task(
                id=f"move:{sku}:{config.RACK_B}->{target}",
                ts=0.0,
                kind="move",
                sku=sku,
                qty=qty,
                src=config.RACK_B,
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
