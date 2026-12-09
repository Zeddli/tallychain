"""App factory, background tick loop (1 Hz).

The tick is a list of steps, each returning the WS messages to broadcast:
  tick_trolleys    -> trolley updates
  detect_missing   -> missing alerts + carton updates
  detect_runout    -> runout alerts (Task 5)
  detect_delays    -> delay alerts (Task 6b)
  plan_strategy    -> strategy plan + auto-applied tasks + forecast (Task 6b)

Tasks are created only through POST /strategy/apply or auto-apply when env
TALLY_AUTO_APPLY=1 (demo default on).
"""

import asyncio
import os
import threading
import time
from contextlib import asynccontextmanager
from dataclasses import asdict

from fastapi import FastAPI

from backend.app import cartons, config, delays, explain, forecast, strategy, tracking
from backend.app.api import ConnectionManager, add_routes
from backend.app.models import Alert
from backend.app.store import Store

VISIBLE_COUNT_WINDOW_S = 2.0
TICK_INTERVAL_S = 1.0
AUTO_APPLY = os.environ.get("TALLY_AUTO_APPLY", "1") == "1"


def _visible_counts(store: Store, now: float) -> dict[str, int]:
    """Cartons seen at each location in the last 2 s. The load-cell count
    (Task 11) floors the pick-face count: the scale weighs cartons the
    overhead camera cannot see under a stack, and its count drops just the
    same when one is removed, so missing detection still fires."""
    counts: dict[str, int] = {}
    for c in store.cartons.values():
        if not c.missing and now - c.last_seen_ts <= VISIBLE_COUNT_WINDOW_S:
            counts[c.location] = counts.get(c.location, 0) + 1
    scale_count = store.scale_counts.get(config.RACK_A)
    if scale_count is not None:
        counts[config.RACK_A] = max(counts.get(config.RACK_A, 0), scale_count)
    return counts


def tick_trolleys(store: Store, now: float) -> list[dict]:
    messages = []
    for tid, t in list(store.trolleys.items()):
        store.trolleys[tid] = tracking.tick_trolley(t, now, t.moved_ts)
        messages.append({"type": "trolley", "data": asdict(store.trolleys[tid])})
    return messages


def detect_missing(store: Store, now: float) -> list[dict]:
    last_cctv = store.last_obs_ts.get("cctv")
    if last_cctv is not None and now - last_cctv > config.LAST_SEEN_AMBER_S:
        # The camera feed stopped: visible counts drop to 0 and every carton
        # would look missing. Pause detection and clear artefact alerts that
        # were raised only because the feed went silent.
        return _clear_silence_missing(store, last_cctv)
    if not config.CARTON_MOVES_FROM_CAMERA:
        # Demo mode: cartons move only on a phone scan, so a carton the
        # camera stopped seeing is not missing — no camera-driven detection.
        return []
    before = {cid: c.missing for cid, c in store.cartons.items()}
    alerts = cartons.find_missing(
        store.cartons, now, _visible_counts(store, now), store.trolleys, store.racks
    )
    store.alerts.extend(alerts)
    messages = [{"type": "alert", "data": asdict(a)} for a in alerts]
    for cid, c in store.cartons.items():
        if c.missing and not before.get(cid, True):
            messages.append({"type": "carton", "data": asdict(c)})
    return messages


def _clear_silence_missing(store: Store, last_cctv: float) -> list[dict]:
    """While the feed is silent: undo missing flags for cartons whose missing
    alert was raised after the last observation (a silent-feed artefact, not
    a real vanish). Alerts raised while the feed was live stay. Idempotent."""
    messages: list[dict] = []
    for a in [a for a in store.alerts if a.kind == "missing" and a.ts > last_cctv]:
        store.alerts.remove(a)
        messages.append({"type": "alert_clear", "id": a.id})
        try:
            marker_id = int(a.id.split("-")[1])  # "missing-114-35"
        except (IndexError, ValueError):
            continue
        c = store.cartons.get(marker_id)
        if c is not None and c.missing:
            c.missing = False
            messages.append({"type": "carton", "data": asdict(c)})
    return messages


def _upsert_alerts(
    store: Store, kind_state: dict[str, Alert], current: list[Alert]
) -> list[dict]:
    """Stable-id alerts (runout / delay): append new ones, update changed ones
    in place, and clear the ones that are no longer true."""
    messages: list[dict] = []
    current_ids = {a.id for a in current}
    for a in current:
        existing = kind_state.get(a.id)
        if existing is None:
            kind_state[a.id] = a
            store.alerts.append(a)
            messages.append({"type": "alert", "data": asdict(a)})
        elif existing.text != a.text or existing.rm_at_risk != a.rm_at_risk:
            idx = store.alerts.index(existing)
            store.alerts[idx] = a
            kind_state[a.id] = a
            messages.append({"type": "alert", "data": asdict(a)})
    for alert_id in [k for k in kind_state if k not in current_ids]:
        expired = kind_state.pop(alert_id)
        if expired in store.alerts:
            store.alerts.remove(expired)
        messages.append({"type": "alert_clear", "id": alert_id})
    return messages


def detect_runout(store: Store, now: float) -> list[dict]:
    stock_by = store.stock_by_rack()
    picks = forecast.picks_by_location(store.events, now)
    alerts = forecast.runout_alerts(stock_by, picks, now, store.waves)
    return _upsert_alerts(store, store.active_runout, alerts)


def detect_delays(store: Store, now: float) -> list[dict]:
    alerts = delays.find_delays(store.trolleys, store.tasks, now, store.racks)
    return _upsert_alerts(store, store.active_delays, alerts)


def detect_shortage(store: Store, now: float) -> list[dict]:
    """Shortage alerts: any stocked rack/SKU combination whose count is
    below that SKU's reserve floor (config.RESERVE_FLOORS, else
    RESERVE_FLOOR). Only SKUs recorded as stocked on that rack are checked
    (Store.mark_stocked), so an empty rack raises no alert by itself.
    Updated in place as cartons are scanned to/from racks."""
    stock_by = store.stock_by_rack()
    alerts: list[Alert] = []
    for rack_id, skus in sorted(store.stocked_skus.items()):
        if rack_id not in store.racks or rack_id != config.RACK_A:
            continue  # shortage = pick face below floor; reserve racks donate
        for sku in sorted(skus):
            floor = config.reserve_floor_of(sku)
            count = stock_by.get((sku, rack_id), 0)
            if count >= floor:
                continue
            alerts.append(
                Alert(
                    id=f"shortage-{sku}-{rack_id}",
                    ts=now,
                    kind="shortage",
                    text=(
                        f"Shortage: {sku} at {config.rack_display(rack_id)} — "
                        f"{count} on hand, {floor} needed"
                    ),
                    rm_at_risk=(floor - count) * config.rm_of(sku),
                    location=rack_id,
                )
            )
    return _upsert_alerts(store, store.active_shortage, alerts)


def _forecast_payload(
    picks: dict[tuple[str, str], list[float]],
    stock_by: dict[tuple[str, str], int],
    waves,
    now: float,
) -> list[dict]:
    out = []
    for (sku, loc), ts_list in picks.items():
        if loc != config.RACK_A:
            continue
        rate = forecast.rate_per_min(ts_list, now, waves, sku, loc)
        if rate <= 0:
            continue
        stock = stock_by.get((sku, loc), 0)
        out.append(
            {
                "sku": sku,
                "location": loc,
                "rate_per_min": rate,
                "minutes_left": stock / rate,
            }
        )
    return out


def plan_strategy(store: Store, now: float) -> list[dict]:
    stock_by = store.stock_by_rack()
    picks = forecast.picks_by_location(store.events, now)
    rates: dict[tuple[str, str], float] = {}
    for key, ts_list in picks.items():
        rate = forecast.rate_per_min(ts_list, now, store.waves, key[0], key[1])
        if rate > 0:
            rates[key] = rate
    open_tasks = {
        tid: t for tid, t in store.tasks.items() if t.status in ("open", "accepted")
    }
    plan = strategy.plan(store.trolleys, stock_by, rates, open_tasks, now, store.racks)
    messages: list[dict] = []
    signature = tuple((a.kind, a.sku, a.src, a.dst) for a in plan.actions)
    if plan.actions and signature != store.plan_signature:
        store.plan_signature = signature
        if AUTO_APPLY:
            plan.auto_applied = True
            for action in plan.actions:
                task = store.create_task(action)
                messages.append({"type": "task", "data": asdict(task)})
        store.current_plan = plan
        messages.append({"type": "strategy", "data": asdict(plan)})
    messages.append(
        {
            "type": "forecast",
            "data": _forecast_payload(picks, stock_by, store.waves, now),
        }
    )
    return messages


def feed_state(store: Store, now: float) -> list[dict]:
    """Per-tick feed health for the dashboard ("Camera feed paused" chip):
    seconds since the cctv source last posted an observation, or null when it
    has never posted."""
    last = store.last_obs_ts.get("cctv")
    age = None if last is None else max(0.0, now - last)
    return [{"type": "feed", "data": {"cctv_age_s": age}}]


TICK_STEPS = [
    feed_state,
    tick_trolleys,
    detect_missing,
    detect_runout,
    detect_delays,
    detect_shortage,
    plan_strategy,
]


def tick(store: Store, now: float) -> list[dict]:
    """One backend tick at time `now`; returns the WS messages to broadcast."""
    messages: list[dict] = []
    for step in TICK_STEPS:
        messages.extend(step(store, now))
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
        # the floor plan starts on layout 0: floor size, rack positions and
        # trolley home all come from backend/app/layouts.py
        app.state.store.apply_layout(0)
        # opening stock: the pick face LOW on MILO-24, the reserve rack full
        if config.SEED_DEMO_INVENTORY:
            app.state.store.seed_inventory()
        app.state.frames = {}  # latest camera JPEG per cam ("overhead", "rack")
        explain.probe_codebuddy_hunyuan()  # use Hunyuan via CodeBuddy if enabled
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
