"""App factory, background tick loop (1 Hz).

The tick is a list of steps; tonight only the modules that exist are included
(`tick_trolleys`, `detect_missing`). Later tasks append their steps:
Task 5 -> runout alerts, Task 6b -> delays + strategy plan.
"""

import asyncio
import threading
import time
from contextlib import asynccontextmanager
from dataclasses import asdict

from fastapi import FastAPI

from backend.app import cartons, tracking
from backend.app.api import ConnectionManager, add_routes
from backend.app.store import Store

VISIBLE_COUNT_WINDOW_S = 2.0
TICK_INTERVAL_S = 1.0


def _visible_counts(cartons_map: dict, now: float) -> dict[str, int]:
    """Cartons seen at each location in the last 2 s (the load-cell count
    raises these where one exists, wired in Task 11)."""
    counts: dict[str, int] = {}
    for c in cartons_map.values():
        if not c.missing and now - c.last_seen_ts <= VISIBLE_COUNT_WINDOW_S:
            counts[c.location] = counts.get(c.location, 0) + 1
    return counts


def tick_trolleys(store: Store, now: float) -> None:
    for tid, t in list(store.trolleys.items()):
        store.trolleys[tid] = tracking.tick_trolley(t, now, t.moved_ts)


def detect_missing(store: Store, now: float) -> tuple[list, list]:
    before = {cid: c.missing for cid, c in store.cartons.items()}
    alerts = cartons.find_missing(
        store.cartons, now, _visible_counts(store.cartons, now), store.trolleys
    )
    store.alerts.extend(alerts)
    newly_missing = [
        store.cartons[cid] for cid, c in store.cartons.items() if c.missing and not before.get(cid, True)
    ]
    return alerts, newly_missing


# Later tasks append their step here (runout, delays, strategy).
TICK_STEPS = [tick_trolleys, detect_missing]


def tick(store: Store, now: float) -> list[dict]:
    """One backend tick at time `now`; returns the WS messages to broadcast."""
    alert_count_before = len(store.alerts)
    missing_before = {cid: c.missing for cid, c in store.cartons.items()}
    for step in TICK_STEPS:
        step(store, now)
    messages = [
        {"type": "trolley", "data": asdict(t)} for t in store.trolleys.values()
    ]
    for alert in store.alerts[alert_count_before:]:
        messages.append({"type": "alert", "data": asdict(alert)})
    for cid, c in store.cartons.items():
        if c.missing and not missing_before.get(cid, True):
            messages.append({"type": "carton", "data": asdict(c)})
    return messages


def _tick_loop(app: FastAPI, stop: threading.Event, loop: asyncio.AbstractEventLoop) -> None:
    manager: ConnectionManager = app.state.manager
    while not stop.is_set():
        messages = tick(app.state.store, time.time())
        for message in messages:
            try:
                asyncio.run_coroutine_threadsafe(manager.broadcast(message), loop)
            except RuntimeError:
                break  # loop closed during shutdown
        stop.wait(TICK_INTERVAL_S)


def create_app(store: Store | None = None, run_tick_loop: bool = True) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI):
        app.state.store = store if store is not None else Store()
        stop_event = None
        if run_tick_loop:
            loop = asyncio.get_running_loop()
            stop_event = threading.Event()
            thread = threading.Thread(
                target=_tick_loop, args=(app, stop_event, loop), daemon=True
            )
            app.state.tick_stop = stop_event
            thread.start()
        yield
        if stop_event is not None:
            stop_event.set()

    app = FastAPI(title="TallyChain", lifespan=lifespan)
    app.state.manager = ConnectionManager()
    add_routes(app, app.state.manager)
    # Demo only: phones and the laptop share the LAN, so any origin is allowed.
    from fastapi.middleware.cors import CORSMiddleware

    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_methods=["*"],
        allow_headers=["*"],
    )
    return app


app = create_app()
