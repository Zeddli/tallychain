"""Delay detection: stalled trolleys, late tasks, staging dwell.

Each rule gives one Alert(kind="delay"). Deduplication across ticks is done
by the caller (main.py) using the stable alert ids produced here: one alert
per stalled trolley / late task while its condition is still true.
"""

from backend.app import config
from backend.app.models import Alert, Task, TrolleyState

VERB = {
    "fetch": "Fetch",
    "move": "Move",
    "reorder": "Reorder",
    "check": "Check",
    "rebalance": "Move",
}


def _carton_rm(trolley: TrolleyState) -> float:
    return sum(qty * config.rm_of(sku) for sku, qty in trolley.contents.items())


def find_delays(
    trolleys: dict[str, TrolleyState], tasks: dict[str, Task], now: float
) -> list[Alert]:
    alerts: list[Alert] = []

    for t in trolleys.values():
        if t.status != "idle":
            continue
        n_cartons = sum(t.contents.values())
        if n_cartons < 1:
            continue
        idle_for = now - t.moved_ts
        if idle_for < config.STALL_AFTER_S:
            continue
        if t.zone == "AISLE":
            alerts.append(
                Alert(
                    id=f"delay-stall-{t.id}",
                    ts=now,
                    kind="delay",
                    text=f"{t.id} stalled in AISLE for {int(idle_for)} s with {n_cartons} cartons",
                    rm_at_risk=_carton_rm(t),
                    location=t.id,
                )
            )
        elif t.zone == "STAGING":
            alerts.append(
                Alert(
                    id=f"delay-dwell-{t.id}",
                    ts=now,
                    kind="delay",
                    text=f"{t.id} waiting in STAGING for {int(idle_for)} s",
                    rm_at_risk=_carton_rm(t),
                    location=t.id,
                )
            )

    for task in tasks.values():
        if task.status != "accepted" or task.accepted_ts is None:
            continue
        late_for = now - task.accepted_ts
        if late_for <= config.TASK_ETA_S:
            continue
        late = int(late_for - config.TASK_ETA_S)
        sku_part = f"{task.qty} × {task.sku} " if task.sku else ""
        alerts.append(
            Alert(
                id=f"delay-late-{task.id}",
                ts=now,
                kind="delay",
                text=f"{VERB[task.kind]} {sku_part}({task.src} → {task.dst}) late by {late} s",
                rm_at_risk=task.qty * config.rm_of(task.sku),
                location=task.dst,
            )
        )
    return alerts
