"""Rebalance + replenish strategy with a before -> after score.

Rules in priority order:
1. FORWARD (sku, location) with minutes_left < RUNOUT_ALERT_MIN: shortfall =
   ceil(rate x COVER_MIN) - stock, minus the in-flight qty of every open or
   accepted fetch/move/reorder task for the same sku with dst FORWARD; then
   skip any action whose kind, sku, src, dst match an open or accepted task,
   whatever its qty (Review Focus 7).
2. Stalled trolley -> a check task to its zone; skipped while a check or
   rebalance task for the same trolley is open or accepted.
3. Rebalance: zones in TARGET_EMPTY_TROLLEYS with fewer idle empty trolleys
   than the target get the nearest idle empty trolley from another zone.

score_after = score recomputed with every action applied (fetch and move add
qty to the FORWARD stock; reorder adds nothing within COVER_MIN).
"""

import math
from dataclasses import replace

from backend.app import config, ladder
from backend.app.models import StrategyPlan, Task, TrolleyState

_INFLIGHT_KINDS = ("fetch", "move", "reorder")


def score(
    stock_by: dict[tuple[str, str], int],
    rates: dict[tuple[str, str], float],
    trolleys: dict[str, TrolleyState],
) -> dict[str, float]:
    """stockout_risk_min = minutes of unmet demand inside COVER_MIN over all
    FORWARD SKUs; rm_at_risk = the same shortfall valued in RM;
    idle_loaded_trolleys = idle trolleys still holding cartons."""
    risk_min = 0.0
    rm = 0.0
    keys = set(stock_by) | {k for k in rates if k[1] == "FORWARD"}
    for sku, loc in keys:
        if loc != "FORWARD":
            continue
        rate = rates.get((sku, loc), 0.0)
        if rate <= 0:
            continue
        stock = stock_by.get((sku, loc), 0)
        unmet = max(0.0, rate * config.COVER_MIN - stock)
        risk_min += unmet / rate
        rm += unmet * config.rm_of(sku)
    idle_loaded = sum(
        1
        for t in trolleys.values()
        if t.status == "idle" and sum(t.contents.values()) > 0
    )
    return {
        "stockout_risk_min": risk_min,
        "rm_at_risk": rm,
        "idle_loaded_trolleys": float(idle_loaded),
    }


def _inflight_qty(sku: str, open_tasks: dict[str, Task]) -> int:
    return sum(
        t.qty
        for t in open_tasks.values()
        if t.kind in _INFLIGHT_KINDS and t.sku == sku and t.dst == "FORWARD"
    )


def _matches_open(action: Task, open_tasks: dict[str, Task]) -> bool:
    return any(
        t.kind == action.kind
        and t.sku == action.sku
        and t.src == action.src
        and t.dst == action.dst
        for t in open_tasks.values()
    )


def _stalled(trolleys: dict[str, TrolleyState], now: float) -> list[TrolleyState]:
    out = []
    for t in trolleys.values():
        n = sum(t.contents.values())
        if (
            t.status == "idle"
            and n >= 1
            and t.zone == "AISLE"
            and now - t.moved_ts >= config.STALL_AFTER_S
        ):
            out.append(t)
    return out


def plan(
    trolleys: dict[str, TrolleyState],
    stock_by: dict[tuple[str, str], int],
    rates: dict[tuple[str, str], float],
    open_tasks: dict[str, Task],
    now: float,
) -> StrategyPlan:
    before = score(stock_by, rates, trolleys)
    actions: list[Task] = []
    reasons: list[str] = []

    # Rule 1: FORWARD run-outs, most urgent first.
    urgent = []
    keys = set(stock_by) | {k for k in rates if k[1] == "FORWARD"}
    for sku, loc in keys:
        if loc != "FORWARD":
            continue
        rate = rates.get((sku, loc), 0.0)
        if rate <= 0:
            continue
        stock = stock_by.get((sku, loc), 0)
        minutes = stock / rate
        if minutes < config.RUNOUT_ALERT_MIN:
            urgent.append((minutes, sku, stock, rate))
    urgent.sort()
    for minutes, sku, stock, rate in urgent:
        shortfall = (
            math.ceil(rate * config.COVER_MIN)
            - stock
            - _inflight_qty(sku, open_tasks)
        )
        if shortfall <= 0:
            continue
        stock_by_zone = {
            zone: qty for (s, zone), qty in stock_by.items() if s == sku
        }
        # Exclude donors whose fetch for this sku is already open or accepted,
        # so the ladder does not allocate their stock before we skip the action.
        raidable = {
            tid: t
            for tid, t in trolleys.items()
            if not any(
                o.kind == "fetch" and o.sku == sku and o.src == tid and o.dst == "FORWARD"
                for o in open_tasks.values()
            )
        }
        acts = ladder.recommend(sku, shortfall, "FORWARD", raidable, stock_by_zone)
        # The in-flight subtraction already reserved qty for any open task a
        # new action would duplicate, so drop it without reallocating.
        acts = [a for a in acts if not _matches_open(a, open_tasks)]
        if not acts:
            continue
        actions.extend(acts)
        first = acts[0]
        if first.kind == "fetch":
            reasons.append(
                f"{sku} runs out in {round(minutes)} min; fetch {first.qty} "
                f"from idle {first.src} instead of reordering"
            )
        elif first.kind == "move":
            reasons.append(
                f"{sku} runs out in {round(minutes)} min; move {first.qty} "
                f"from RESERVE instead of reordering"
            )
        else:
            total = sum(a.qty for a in acts)
            reasons.append(
                f"{sku} runs out in {round(minutes)} min; reorder {total} to "
                f"cover the demand"
            )
        for extra in acts[1:]:
            if extra.kind == "fetch":
                reasons.append(
                    f"Then fetch {extra.qty} from idle {extra.src} for {sku}"
                )
            elif extra.kind == "move":
                reasons.append(f"Then move {extra.qty} from RESERVE for {sku}")
            else:
                reasons.append(f"Then reorder {extra.qty} of {sku}")

    # Rule 2: stalled trolleys get a check task.
    for t in _stalled(trolleys, now):
        if any(
            o.src == t.id and o.kind in ("check", "rebalance")
            for o in open_tasks.values()
        ):
            continue
        n = sum(t.contents.values())
        rm = sum(q * config.rm_of(s) for s, q in t.contents.items())
        actions.append(
            Task(
                id=f"check:{t.id}:{t.id}->{t.zone}",
                ts=now,
                kind="check",
                sku="",
                qty=0,
                src=t.id,
                dst=t.zone,
            )
        )
        reasons.append(
            f"{t.id} stalled in {t.zone} with {n} cartons "
            f"(RM {rm:.0f} at risk) — send a check"
        )

    # Rule 3: rebalance empty trolleys toward the target zones.
    for zone, target in config.TARGET_EMPTY_TROLLEYS.items():
        idle_empty = [
            t
            for t in trolleys.values()
            if t.status == "idle" and sum(t.contents.values()) == 0
        ]
        in_zone = [t for t in idle_empty if t.zone == zone]
        need = target - len(in_zone)
        if need <= 0:
            continue
        x_min, x_max = config.ZONES[zone]
        cx = (x_min + x_max) / 2.0
        donors = [t for t in idle_empty if t.zone != zone]
        donors.sort(key=lambda t: (abs(t.x - cx) + abs(t.y - config.BOARD_H_CM / 2)))
        for t in donors[:need]:
            if any(o.src == t.id and o.kind == "rebalance" for o in open_tasks.values()):
                continue
            actions.append(
                Task(
                    id=f"rebalance:{t.id}:{t.id}->{zone}",
                    ts=now,
                    kind="rebalance",
                    sku="",
                    qty=0,
                    src=t.id,
                    dst=zone,
                )
            )
            reasons.append(f"Move empty {t.id} to {zone} so stock can move faster")

    # score_after: apply fetch/move to FORWARD stock and to the trolleys.
    after_stock = dict(stock_by)
    after_trolleys = {
        tid: replace(t, contents=dict(t.contents)) for tid, t in trolleys.items()
    }
    for a in actions:
        if a.kind in ("fetch", "move"):
            key = (a.sku, a.dst)
            after_stock[key] = after_stock.get(key, 0) + a.qty
        if a.kind == "fetch" and a.src in after_trolleys:
            t = after_trolleys[a.src]
            t.contents[a.sku] = max(0, t.contents.get(a.sku, 0) - a.qty)
    after = score(after_stock, rates, after_trolleys)

    return StrategyPlan(
        ts=now,
        actions=actions,
        reasons=reasons,
        score_before=before,
        score_after=after,
    )
