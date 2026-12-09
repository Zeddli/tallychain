"""Replenishment planning: concrete move steps that bring every rack back
above its reserve floor, plus a rebalance suggestion for the rack that
donates stock.

Deterministic Python computes every number and step; the explanation wording
goes through explain.explain_replenish (Hunyuan when configured, rule-based
otherwise). The planner never invents stock: quantities come from the
carton states, donors must physically hold the SKU.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from backend.app import config

if TYPE_CHECKING:
    from backend.app.store import Store


def _level_of(store: Store, sku: str, rack: str) -> int:
    """A shelf level in `rack` that currently holds `sku` (1 when unknown)."""
    for c in store.cartons.values():
        if c.sku == sku and c.location == rack and not c.missing and c.level:
            return c.level
    return 1


def build_plan(store: Store) -> dict:
    """{"summary", "steps", "shortages"} for POST /replenish/plan."""
    stock_by = store.stock_by_rack()
    # counts after the planned moves, so rebalance advice reflects them
    planned = dict(stock_by)
    steps: list[str] = []
    shortages: list[dict] = []
    # only rack/SKU combinations that are actually stocked on that rack
    # only the pick face is replenished; other racks are reserve (donors)
    for rack_id in [r for r in store.racks if r == config.RACK_A]:
        for sku in sorted(store.stocked_skus.get(rack_id, set())):
            floor = config.reserve_floor_of(sku)
            count = planned.get((sku, rack_id), 0)
            if count >= floor:
                continue
            need = floor - count
            shortages.append(
                {"sku": sku, "rack": rack_id, "count": count, "floor": floor, "need": need}
            )
            donors = sorted(
                (
                    (c, r)
                    for (s, r), c in stock_by.items()
                    if s == sku and r != rack_id and c > 0
                ),
                reverse=True,
            )
            if not donors:
                steps.append(
                    f"Reorder {need} x {sku} — no other rack holds it"
                )
                continue
            src_count, src = donors[0]
            qty = min(need, src_count)
            level = _level_of(store, sku, src)
            steps.append(
                f"Move {qty} x {sku} from {config.rack_display(src)} level {level} "
                f"to {config.rack_display(rack_id)} level 1 using T1"
            )
            planned[(sku, src)] = src_count - qty
            planned[(sku, rack_id)] = count + qty
            src_after = planned[(sku, src)]
            if src_after < config.reserve_floor_of(sku):
                steps.append(
                    f"Rebalance: {config.rack_display(src)} is drawn down to "
                    f"{src_after} x {sku} (floor {config.reserve_floor_of(sku)}); "
                    "top it up from the next delivery"
                )
    if not steps:
        return {
            "summary": "All racks are above their reserve floors.",
            "steps": [],
            "shortages": [],
        }
    summary = f"{len(shortages)} shortage{'s' if len(shortages) != 1 else ''}: " + ", ".join(
        f"{s['sku']} at {config.rack_display(s['rack'])} ({s['count']}/{s['floor']})"
        for s in shortages
    )
    return {"summary": summary, "steps": steps, "shortages": shortages}
