"""FastAPI routes + WebSocket broadcast.

Wired routes: /observations, /handovers, /scan, /scan/identify, /scan/photo,
/floor, /floor/regenerate, /trolleys/{id}/button, /scale, /trolleys/{id}/task,
/tasks (check), /tasks/{id}/accept|done|cancel, /waves, /state, /search,
/strategy, /strategy/apply, /whatif (Task 9b), /ws.
"""

import asyncio
import hashlib
import time
from dataclasses import asdict

import cv2
import numpy as np
from fastapi import (
    FastAPI,
    File,
    Form,
    HTTPException,
    Query,
    Request,
    Response,
    UploadFile,
    WebSocket,
    WebSocketDisconnect,
)
from fastapi.responses import StreamingResponse

from backend.app import calibration, explain, replenish, search
from backend.app import config
from backend.app.models import Alert, CartonState, Observation, PickWave, Task
from sim.simulator import (
    DEFAULT_DEMAND_PER_HOUR,
    DEFAULT_SHIFT_MINUTES,
    WHATIF_METRIC_KEYS,
    WhatIfParams,
    proposed_placement,
    simulate_with_timeline,
)
from vision.worker import tuned_params as _tuned_aruco_params

_RACK_LETTERS = ("A", "B", "C", "D")  # first rack = pick face RACK-A


class ConnectionManager:
    """All connected WebSocket dashboard clients."""

    def __init__(self) -> None:
        self.active: list[WebSocket] = []

    async def connect(self, ws: WebSocket) -> None:
        await ws.accept()
        self.active.append(ws)

    def disconnect(self, ws: WebSocket) -> None:
        if ws in self.active:
            self.active.remove(ws)

    async def broadcast(self, message: dict) -> None:
        for ws in list(self.active):
            try:
                await ws.send_json(message)
            except Exception:
                self.disconnect(ws)


def _snapshot(store) -> dict:
    return {
        "type": "snapshot",
        "floor": dict(store.floor),
        "layout": store.layout_payload(),
        "racks": store.racks_payload(),
        "trolleys": [asdict(t) for t in store.trolleys.values()],
        "cartons": [asdict(c) for c in store.cartons.values()],
        "alerts": [asdict(a) for a in store.alerts],
        "tasks": [asdict(t) for t in store.tasks.values()],
    }


_ARUCO_DICT = cv2.aruco.getPredefinedDictionary(cv2.aruco.DICT_4X4_250)
# handover photos show the small 1 cm carton markers: use the tuned params
_DETECTOR = cv2.aruco.ArucoDetector(_ARUCO_DICT, _tuned_aruco_params())


def _decode_carton_ids(png_bytes: bytes) -> list[int]:
    """Count carton markers in a photo. The image itself never leaves the laptop."""
    data = np.frombuffer(png_bytes, dtype=np.uint8)
    image = cv2.imdecode(data, cv2.IMREAD_COLOR)
    if image is None:
        return []
    corners, ids, _ = _DETECTOR.detectMarkers(image)
    if ids is None:
        return []
    return sorted(
        {
            int(i)
            for i in ids.flatten()
            if config.CARTON_ID_LO <= int(i) <= config.CARTON_ID_HI
        }
    )


def _parse_whatif_params(body: dict) -> WhatIfParams:
    """Validate the /whatif body into WhatIfParams (422 on anything off)."""

    def _int(name: str, lo: int, hi: int, default: int) -> int:
        v = body.get(name, default)
        if isinstance(v, bool):
            raise HTTPException(status_code=422, detail=f"{name} must be an integer")
        if isinstance(v, float) and v.is_integer():
            v = int(v)
        if not isinstance(v, int):
            raise HTTPException(status_code=422, detail=f"{name} must be an integer")
        if not lo <= v <= hi:
            raise HTTPException(status_code=422, detail=f"{name} must be {lo}-{hi}")
        return v

    return WhatIfParams(
        trolleys=_int("trolleys", 1, 6, 3),
        racks=_int("racks", 1, 4, 2),
        cameras=_int("cameras", 1, 4, 1),  # table setup: a single overhead phone
        demand_per_hour=_int("demand_per_hour", 0, 1000, DEFAULT_DEMAND_PER_HOUR),
        reserve_floor=_int("reserve_floor", 0, 1000, config.RESERVE_FLOOR),
        shift_minutes=_int("shift_minutes", 1, 480, DEFAULT_SHIFT_MINUTES),
    )


def _scan_destinations(store) -> set[str]:
    """Valid scan destinations: trolleys T1-T3, the store's racks, FLOOR."""
    out = set(config.TROLLEY_MARKERS.values()) | set(store.trolleys.keys())
    out |= set(store.racks.keys())
    out.add("FLOOR")
    return out


def _scan_target_point(
    store, to: str
) -> tuple[float, float] | None:
    """Floor point a carton scanned onto `to` is drawn at (None = FLOOR keeps
    its own coordinates)."""
    t = store.trolleys.get(to)
    if t is not None:
        return t.x, t.y
    r = store.racks.get(to)
    if r is not None:
        return r.x, r.y
    return None


def _apply_scan(store, carton_ref, to: str) -> CartonState:
    """POST /scan core: set the carton's location immediately."""
    if isinstance(carton_ref, bool) or carton_ref is None:
        raise HTTPException(
            status_code=422, detail="carton must be a marker id (100-249) or its id as a string"
        )
    marker_id: int
    if isinstance(carton_ref, int):
        marker_id = carton_ref
    elif isinstance(carton_ref, str) and carton_ref.strip().isdigit():
        marker_id = int(carton_ref.strip())
    else:
        raise HTTPException(
            status_code=422, detail="carton must be a marker id (100-249) or its id as a string"
        )
    if not config.CARTON_ID_LO <= marker_id <= config.CARTON_ID_HI:
        raise HTTPException(
            status_code=422,
            detail=f"carton marker ids are {config.CARTON_ID_LO}-{config.CARTON_ID_HI}",
        )
    now = time.time()
    point = _scan_target_point(store, to)
    carton = store.cartons.get(marker_id)
    src = None
    if carton is None and to not in store.racks:
        # an unknown sticker scanned onto a trolley/floor was physically taken
        # off a rack: take one carton of that SKU off the pick face (else the
        # reserve) so the rack count drops, and re-key it to this sticker
        sku = config.sku_of(marker_id)
        for rack_id in (config.RACK_A, config.RACK_B):
            # the runner takes from the top shelf first (highest level)
            taken = max(
                (c for c in store.cartons.values() if c.sku == sku and c.location == rack_id),
                key=lambda c: (c.level or 0, c.marker_id),
                default=None,
            )
            if taken is not None:
                del store.cartons[taken.marker_id]
                break
    if carton is None:
        # unknown carton: create it the same way a first camera sighting does
        carton = CartonState(
            marker_id=marker_id,
            sku=config.sku_of(marker_id) or "UNKNOWN",
            location=to,
            x=point[0] if point else config.BOARD_W_CM / 2.0,
            y=point[1] if point else config.BOARD_H_CM / 2.0,
            last_seen_ts=now,
            missing=False,
        )
        store.cartons[marker_id] = carton
    else:
        src = carton.location
        carton.location = to
        carton.level = None  # a scan onto a rack keeps level unknown
        if point is not None:
            carton.x, carton.y = point
        carton.missing = False
        carton.last_seen_ts = now
    store.log_event(
        "scan",
        {
            "ts": now,
            "marker_id": marker_id,
            "sku": carton.sku,
            "src": src,
            "dst": to,
        },
    )
    return carton


async def _broadcast_trolleys_after_scan(
    store, manager: ConnectionManager, location: str
) -> None:
    """After a scan: refresh trolley contents and push the affected trolley
    (the destination when it is a trolley; the source's contents change too,
    so in doubt every trolley is pushed)."""
    store._refresh_trolley_contents()
    if location in store.trolleys:
        trolleys = [store.trolleys[location]]
    else:
        trolleys = list(store.trolleys.values())
    for t in trolleys:
        await manager.broadcast({"type": "trolley", "data": asdict(t)})


# After a carton is loaded onto a trolley, the trolley backs out of the
# rack and returns (it pulls away with the stock, then re-parks).
_SHUTTLE_DELAY_S = 5.0
_SHUTTLE_CM = 30.0
_shuttles: dict[str, asyncio.Task] = {}


async def _shuttle(store, manager: ConnectionManager, tid: str) -> None:
    await asyncio.sleep(_SHUTTLE_DELAY_S)
    t0 = store.trolleys.get(tid)
    if t0 is None:
        return
    home_x, home_y = t0.x, t0.y

    def place(x: float, moving: bool, reversing: bool):
        # the tick loop replaces TrolleyState objects: always edit the live one
        t = store.trolleys.get(tid)
        if t is None:
            return None
        now = time.time()
        t.x, t.y = x, home_y
        t.status = "moving" if moving else "idle"
        t.reversing = reversing
        t.last_seen_ts = now
        # moving: fresh moved_ts; parked: old enough that the tick keeps it idle
        t.moved_ts = now if moving else now - config.IDLE_AFTER_S - 1
        return t

    async def drive(x0: float, x1: float, reversing: bool, seconds: float) -> None:
        steps = max(1, int(seconds / 0.08))
        for i in range(1, steps + 1):
            k = i / steps
            k = k * k * (3 - 2 * k)  # ease in/out
            t = place(x0 + (x1 - x0) * k, True, reversing)
            if t is None:
                return
            await manager.broadcast({"type": "trolley", "data": asdict(t)})
            await asyncio.sleep(0.08)

    try:
        await drive(home_x, home_x + _SHUTTLE_CM, True, 2.2)
        t = place(home_x + _SHUTTLE_CM, False, False)
        if t is not None:
            await manager.broadcast({"type": "trolley", "data": asdict(t)})
        await asyncio.sleep(1.0)
        await drive(home_x + _SHUTTLE_CM, home_x, False, 2.2)
    finally:
        t = place(home_x, False, False)
        if t is not None:
            await manager.broadcast({"type": "trolley", "data": asdict(t)})


def _start_shuttle(store, manager: ConnectionManager, tid: str) -> None:
    if tid not in store.trolleys:
        return
    old = _shuttles.get(tid)
    if old is not None and not old.done():
        return  # already on its way; one trip per load is enough
    _shuttles[tid] = asyncio.create_task(_shuttle(store, manager, tid))


def add_routes(app: FastAPI, manager: ConnectionManager) -> None:
    @app.post("/observations")
    async def post_observations(request: Request, obs: list[Observation]) -> dict:  # type: ignore[name-defined]
        store = request.app.state.store
        store.add_observations(obs)
        # Push what changed: trolleys seen in the batch + cartons seen in it.
        seen_trolleys = {config.TROLLEY_MARKERS[o.marker_id] for o in obs if o.marker_id in config.TROLLEY_MARKERS}
        seen_cartons = {
            o.marker_id
            for o in obs
            if config.CARTON_ID_LO <= o.marker_id <= config.CARTON_ID_HI and o.marker_id in store.cartons
        }
        for tid in seen_trolleys:
            await manager.broadcast({"type": "trolley", "data": asdict(store.trolleys[tid])})
        for cid in seen_cartons:
            await manager.broadcast({"type": "carton", "data": asdict(store.cartons[cid])})
        return {"added": len(obs)}

    @app.post("/handovers")
    async def post_handover(request: Request, location: str = Form(...), photo: UploadFile = File(...)) -> dict:
        png_bytes = await photo.read()
        marker_ids = _decode_carton_ids(png_bytes)
        sha = hashlib.sha256(png_bytes).hexdigest()
        # The photo stays on the laptop; only the fingerprint is recorded.
        camera_count = sum(
            1
            for c in request.app.state.store.cartons.values()
            if c.location == location and not c.missing
        )
        match = camera_count == len(marker_ids)
        store = request.app.state.store
        store.log_event(
            "handover",
            {
                "ts": time.time(),
                "location": location,
                "photo_sha256": sha,
                "count": len(marker_ids),
                "camera_count": camera_count,
                "match": match,
            },
        )
        if not match:
            alert = Alert(
                id=f"check-{location}-{int(time.time() * 1000)}",
                ts=time.time(),
                kind="check",
                text=f"{location} photo shows {len(marker_ids)}, camera shows {camera_count}",
                rm_at_risk=0.0,
                location=location,
            )
            store.alerts.append(alert)
            await manager.broadcast({"type": "alert", "data": asdict(alert)})
        return {
            "count": len(marker_ids),
            "marker_ids": marker_ids,
            "photo_sha256": sha,
            "camera_count": camera_count,
            "match": match,
        }

    # ---- phone scan: cartons move only on a scan, never from the camera ----

    @app.post("/scan")
    async def scan_carton(request: Request, body: dict) -> dict:
        """Set a carton's location immediately (demo mode: the cameras never
        move cartons). Body {"carton": <marker id int or id string>, "to":
        "T1" | "RACK-A" | ... | "FLOOR"}. Unknown carton: created with its
        default SKU, like a first camera sighting. Bad "to": 422."""
        store = request.app.state.store
        to = body.get("to")
        if not isinstance(to, str) or to not in _scan_destinations(store):
            raise HTTPException(
                status_code=422,
                detail="to must be a trolley (T1-T3), a rack (RACK-A, RACK-B) or FLOOR",
            )
        carton = _apply_scan(store, body.get("carton"), to)
        store.mark_stocked(to, carton.sku)
        # full snapshot: a re-keyed carton also disappears from its rack
        await manager.broadcast(_snapshot(store))
        await _broadcast_trolleys_after_scan(store, manager, carton.location)
        if getattr(request.app.state, "shuttle_on_load", True):
            _start_shuttle(store, manager, to)
        return asdict(carton)

    @app.post("/scan/photo")
    async def scan_photo(request: Request, to: str = Form(...), image: UploadFile = File(...)) -> dict:
        """Decode the ArUco ids in a sticker photo (same DICT_4X4_250 detector
        as vision/, trolley markers ignored) and apply /scan for each carton."""
        store = request.app.state.store
        if not isinstance(to, str) or to not in _scan_destinations(store):
            raise HTTPException(
                status_code=422,
                detail="to must be a trolley (T1-T3), a rack (RACK-A, RACK-B) or FLOOR",
            )
        png_bytes = await image.read()
        marker_ids = _decode_carton_ids(png_bytes)
        applied = []
        for mid in marker_ids:
            carton = _apply_scan(store, mid, to)
            store.mark_stocked(to, carton.sku)
            applied.append({"carton": mid, "sku": carton.sku, "location": to})
        await manager.broadcast(_snapshot(store))
        await _broadcast_trolleys_after_scan(store, manager, to)
        return {"marker_ids": marker_ids, "applied": applied}

    @app.post("/scan/identify")
    async def scan_identify(request: Request, image: UploadFile = File(...)) -> dict:
        """Read-only sticker check for the phone: decode the ArUco ids in a
        photo (same DICT_4X4_250 detector as vision/, trolley markers
        ignored) and report each carton's SKU and where it is now. Nothing
        changes: unknown carton ids still get their SKU from config.sku_of
        with location None; no marker found -> {"cartons": []}."""
        store = request.app.state.store
        png_bytes = await image.read()
        marker_ids = _decode_carton_ids(png_bytes)
        cartons = []
        for mid in marker_ids:
            c = store.cartons.get(mid)
            if c is None:
                label = "New carton"
            elif c.location in store.trolleys:
                label = f"On {c.location}"
            elif c.location in store.racks:
                label = config.rack_display(c.location)
                if c.level is not None:
                    label = f"{label}, level {c.level}"
            elif c.location == "FLOOR":
                label = "On the floor"
            else:
                label = c.location
            cartons.append(
                {
                    "marker_id": mid,
                    "sku": c.sku if c is not None else (config.sku_of(mid) or "UNKNOWN"),
                    "location": c.location if c is not None else None,
                    "level": c.level if c is not None else None,
                    "location_label": label,
                }
            )
        return {"cartons": cartons}

    @app.post("/trolleys/{tid}/button")
    async def trolley_button(tid: str, request: Request) -> dict:
        store = request.app.state.store
        trolley = store.trolleys.get(tid)
        if trolley is None:
            raise HTTPException(status_code=404, detail="unknown trolley")
        done = False
        # An accepted task assigned to this trolley (or sourced from it) is completed.
        candidates = [trolley.task_id] if trolley.task_id else []
        candidates += [t.id for t in store.tasks.values() if t.src == tid and t.status == "accepted"]
        for task_id in candidates:
            task = store.tasks.get(task_id)
            if task is not None and task.status == "accepted":
                task.status = "done"
                await manager.broadcast({"type": "task", "data": asdict(task)})
                done = True
        return {"done": done}

    @app.post("/scale")
    async def scale(request: Request, body: dict) -> dict:
        store = request.app.state.store
        store.log_event("scale", {"ts": time.time(), **body})
        grams = body.get("grams")
        if isinstance(grams, (int, float)) and body.get("location") and body.get("sku"):
            count = store.apply_scale(body["location"], body["sku"], float(grams))
        else:
            count = None
        return {"ok": True, "count": count}

    @app.get("/trolleys/{tid}/task")
    async def trolley_task(tid: str, request: Request) -> dict:
        store = request.app.state.store
        trolley = store.trolleys.get(tid)
        if trolley is None:
            raise HTTPException(status_code=404, detail="unknown trolley")
        task = store.tasks.get(trolley.task_id) if trolley.task_id else None
        return {"task_id": trolley.task_id, "status": task.status if task else None}

    @app.post("/tasks/{task_id}/accept")
    async def accept_task(task_id: str, request: Request) -> dict:
        store = request.app.state.store
        task = store.tasks.get(task_id)
        if task is None:
            raise HTTPException(status_code=404, detail="unknown task")
        if task.status == "open":
            task.status = "accepted"
            task.accepted_ts = time.time()
            await manager.broadcast({"type": "task", "data": asdict(task)})
        return asdict(task)

    @app.post("/tasks/{task_id}/done")
    async def done_task(task_id: str, request: Request) -> dict:
        store = request.app.state.store
        task = store.tasks.get(task_id)
        if task is None:
            raise HTTPException(status_code=404, detail="unknown task")
        task.status = "done"
        await manager.broadcast({"type": "task", "data": asdict(task)})
        return asdict(task)

    @app.post("/tasks/{task_id}/cancel")
    async def cancel_task(task_id: str, request: Request) -> dict:
        store = request.app.state.store
        task = store.tasks.get(task_id)
        if task is None:
            raise HTTPException(status_code=404, detail="unknown task")
        task.status = "cancelled"
        await manager.broadcast({"type": "task", "data": asdict(task)})
        return asdict(task)

    @app.post("/tasks")
    async def create_check_task(request: Request, body: dict) -> dict:
        """Create a check task (the dashboard's "Send check" button)."""
        if body.get("kind", "check") != "check":
            raise HTTPException(status_code=422, detail="only check tasks can be created here")
        store = request.app.state.store
        src = body.get("src") or ""
        dst = body.get("dst") or src
        task = store.create_task(
            Task(id=f"check:{src}->{dst}", ts=time.time(), kind="check", sku="", qty=0, src=src, dst=dst)
        )
        await manager.broadcast({"type": "task", "data": asdict(task)})
        return asdict(task)

    @app.post("/floor")
    async def post_floor(request: Request, body: dict) -> dict:
        """Floor plan size in cm from the vision worker (frame / px_per_cm).

        Kept for manual posts; the live worker no longer calls this every
        frame — the floor plan is rebuilt on demand via POST /floor/regenerate.
        """
        store = request.app.state.store
        w, h = body.get("w"), body.get("h")
        if not isinstance(w, (int, float)) or not isinstance(h, (int, float)):
            raise HTTPException(status_code=422, detail="w and h required")
        if store.set_floor(float(w), float(h)):
            await manager.broadcast({"type": "floor", "data": dict(store.floor)})
        return {"floor": store.floor}

    @app.post("/floor/regenerate")
    async def regenerate_floor(request: Request) -> dict:
        """Switch to the next floor layout (cycles 0 -> 1 -> 0 ...).

        Rebuilds the floor plan and racks in the store from
        backend/app/layouts.py, re-seats rack cartons and re-homes trolleys,
        then broadcasts everything that moved. Works with or without a
        camera frame."""
        store = request.app.state.store
        result = store.apply_layout(store.layout_index + 1)
        await manager.broadcast({"type": "floor", "data": dict(store.floor)})
        for rack in store.racks.values():
            await manager.broadcast({"type": "rack", "data": asdict(rack)})
        for t in store.trolleys.values():
            await manager.broadcast({"type": "trolley", "data": asdict(t)})
        for c in store.cartons.values():
            if c.location in store.racks:
                await manager.broadcast({"type": "carton", "data": asdict(c)})
        return {
            "layout": result["index"],
            "name": result["name"],
            "floor": result["floor"],
            "racks": result["racks"],
        }

    # ---- live camera relay: any number of browsers watch one camera ----

    @app.get("/camera/stream")
    async def camera_stream(request: Request, cam: str = "overhead"):
        """MJPEG relay of the latest frame from the vision worker.

        Each client gets its own async generator pulling the newest frame
        (~10 fps from the worker); the single-client camera stream itself is
        held by the worker only. Stops cleanly on disconnect; with no frame
        yet it stays open and sends nothing (the browser keeps waiting)."""
        if cam not in ("overhead", "rack"):
            raise HTTPException(status_code=422, detail="cam must be overhead or rack")
        boundary = "tallyframe"

        async def gen():
            last: bytes | None = None
            while True:
                if await request.is_disconnected():
                    return
                frame = request.app.state.frames.get(cam)
                if frame is not None and frame is not last:
                    last = frame
                    yield (
                        b"--" + boundary.encode()
                        + b"\r\nContent-Type: image/jpeg\r\n\r\n"
                        + frame
                        + b"\r\n"
                    )
                    await asyncio.sleep(0.1)  # ~10 fps per client
                else:
                    await asyncio.sleep(0.05)

        return StreamingResponse(
            gen(),
            media_type=f"multipart/x-mixed-replace; boundary={boundary}",
        )

    # ---- table calibration (/setup page; the camera frames stay on the laptop) ----

    @app.post("/calibration/frame")
    async def post_calibration_frame(
        request: Request, cam: str = "overhead", src: str | None = None
    ) -> dict:
        """Latest JPEG from a vision worker, kept in memory only."""
        if cam not in ("overhead", "rack"):
            raise HTTPException(status_code=422, detail="cam must be overhead or rack")
        body = await request.body()
        if not body:
            raise HTTPException(status_code=422, detail="empty frame")
        request.app.state.frames[cam] = body
        if src and src.startswith("http"):
            if not hasattr(request.app.state, "sources"):
                request.app.state.sources = {}
            request.app.state.sources[cam] = src
        return {"ok": True}

    @app.get("/calibration/source")
    async def calibration_source(request: Request, cam: str = "overhead") -> dict:
        """The camera's own live stream URL (for smooth video in /setup)."""
        return {"url": getattr(request.app.state, "sources", {}).get(cam)}

    @app.get("/calibration/snapshot")
    async def calibration_snapshot(request: Request, cam: str = "overhead"):
        frame = request.app.state.frames.get(cam)
        if frame is None:
            raise HTTPException(status_code=404, detail="no frame yet; is the worker running?")
        return Response(content=frame, media_type="image/jpeg")

    @app.get("/calibration/racks")
    async def get_calibration_racks(request: Request) -> dict:
        return {"racks": calibration.load_racks()}

    @app.post("/calibration/racks")
    async def post_calibration_racks(request: Request, racks: list[dict]) -> dict:
        """Racks drawn in /setup: [{"id"?,"x","y","w","h"}] in floor cm.

        Ids are assigned by list order (first = pick face RACK-A); 1-4 racks.
        """
        if not isinstance(racks, list) or not 1 <= len(racks) <= len(_RACK_LETTERS):
            raise HTTPException(status_code=422, detail=f"1-{len(_RACK_LETTERS)} racks required")
        store = request.app.state.store
        cleaned = []
        for i, r in enumerate(racks):
            try:
                cleaned.append(
                    {
                        "id": f"RACK-{_RACK_LETTERS[i]}",
                        "x": float(r["x"]),
                        "y": float(r["y"]),
                        "w": float(r["w"]),
                        "h": float(r["h"]),
                    }
                )
            except (KeyError, TypeError, ValueError):
                raise HTTPException(status_code=422, detail="each rack needs x, y, w, h")
        if any(r["w"] <= 0 or r["h"] <= 0 for r in cleaned):
            raise HTTPException(status_code=422, detail="rack w and h must be positive")
        store.apply_calibration_racks(cleaned)
        for rack in store.racks.values():
            await manager.broadcast({"type": "rack", "data": asdict(rack)})
        return {"racks": store.racks_payload()}

    @app.get("/calibration/rackcam")
    async def get_rackcam(request: Request) -> dict:
        return {"rackcam": calibration.load_rackcam()}

    @app.post("/calibration/rackcam")
    async def post_rackcam(request: Request, rackcam: dict) -> dict:
        """Shelf lines per rack from the /setup "Rack camera" tab.

        {"RACK-A": {"lines": [{"y", "x0", "x1"}, ...]}} in rack-camera
        pixels; lines are stored bottom-first (level 1 = floor shelf),
        up to RACK_LEVELS lines per rack.
        """
        if not isinstance(rackcam, dict):
            raise HTTPException(status_code=422, detail="object of rack -> lines required")
        cleaned: dict[str, dict] = {}
        for rack, view in rackcam.items():
            if rack not in {f"RACK-{c}" for c in _RACK_LETTERS}:
                raise HTTPException(status_code=422, detail=f"unknown rack: {rack}")
            lines = view.get("lines", []) if isinstance(view, dict) else []
            if not 1 <= len(lines) <= config.RACK_LEVELS:
                raise HTTPException(
                    status_code=422,
                    detail=f"{rack}: 1-{config.RACK_LEVELS} shelf lines required",
                )
            try:
                cleaned[rack] = {
                    "lines": [
                        {"y": float(l["y"]), "x0": float(l["x0"]), "x1": float(l["x1"])}
                        for l in lines
                    ]
                }
            except (KeyError, TypeError, ValueError):
                raise HTTPException(status_code=422, detail="each line needs y, x0, x1")
        calibration.save_rackcam(cleaned)
        return {"rackcam": cleaned}

    @app.get("/state")
    async def get_state(request: Request) -> dict:
        store = request.app.state.store
        return {
            "floor": dict(store.floor),
            "layout": store.layout_payload(),
            "racks": store.racks_payload(),
            "trolleys": [asdict(t) for t in store.trolleys.values()],
            "cartons": [asdict(c) for c in store.cartons.values()],
            "alerts": [asdict(a) for a in store.alerts],
            "tasks": [asdict(t) for t in store.tasks.values()],
        }

    @app.websocket("/ws")
    async def ws_endpoint(ws: WebSocket) -> None:
        await manager.connect(ws)
        try:
            await ws.send_json(_snapshot(ws.app.state.store))
            while True:
                await ws.receive_text()  # keepalive / ignore client messages
        except WebSocketDisconnect:
            manager.disconnect(ws)

    # ---- routes wired by Task 5, 6 and 6b ----

    @app.get("/search")
    async def search_sku(sku: str, request: Request) -> dict:
        store = request.app.state.store
        return {
            "sku": sku,
            "results": search.where(sku, store.trolleys, store.cartons, store.racks),
        }

    @app.get("/strategy")
    async def get_strategy(request: Request) -> dict:
        plan = request.app.state.store.current_plan
        if plan is None:
            return {"plan": None, "explain": ""}
        return {"plan": asdict(plan), "explain": explain.explain(plan)}

    @app.post("/strategy/apply")
    async def apply_strategy(request: Request) -> dict:
        store = request.app.state.store
        plan = store.current_plan
        if plan is None:
            raise HTTPException(status_code=404, detail="no plan yet")
        open_sigs = {
            (t.kind, t.sku, t.src, t.dst)
            for t in store.tasks.values()
            if t.status in ("open", "accepted")
        }
        created = []
        for action in plan.actions:
            if (action.kind, action.sku, action.src, action.dst) in open_sigs:
                continue
            task = store.create_task(action)
            created.append(task)
            await manager.broadcast({"type": "task", "data": asdict(task)})
        return {"created": [asdict(t) for t in created]}

    @app.post("/waves")
    async def post_wave(wave: PickWave, request: Request) -> dict:
        store = request.app.state.store
        store.waves.append(wave)
        store.log_event("wave", {"ts": time.time(), **asdict(wave)})
        return {"ok": True}

    @app.post("/replenish/plan")
    async def replenish_plan(request: Request) -> dict:
        """Concrete replenishment steps for the current shortages (e.g. move
        MILO-24 from the reserve rack to the pick face using T1, plus a
        rebalance suggestion). The explanation goes through Hunyuan when
        HUNYUAN_API_KEY is set, rule-based text otherwise (source: "hunyuan"
        | "rules")."""
        store = request.app.state.store
        plan = replenish.build_plan(store)
        # the AI call can take ~10 s: run it off the event loop
        explanation, source = await asyncio.to_thread(
            explain.explain_replenish, plan["summary"], plan["steps"], plan["shortages"]
        )
        return {
            "summary": plan["summary"],
            "steps": plan["steps"],
            "explain": explanation,
            "source": source,
        }

    @app.post("/whatif")
    async def whatif(
        request: Request,
        body: dict,
        with_explain: bool = Query(True, alias="explain"),
    ) -> dict:
        """Task 9b: run the headless simulator twice — once with the current
        settings, once with the body's parameters — and return both runs'
        metrics with deltas. Each run also carries a replay timeline (trolley
        positions in this floor's coordinates, per-rack stock and the
        window's events, sampled every 30 simulated seconds) so the page can
        play the shift back.

        The simulation returns in well under a second; the plain-language
        explanation can take ~10 s when an AI backend is configured, so the
        page calls this with ?explain=0 and fetches POST /whatif/explain in
        parallel. The default (no flag) still returns "explain" + "source"
        for backward compatibility."""
        store = request.app.state.store
        before_params = WhatIfParams(
            trolleys=len(store.trolleys) or 3,
            racks=len(store.racks) or len(config.RACK_IDS),
            cameras=1,
            demand_per_hour=DEFAULT_DEMAND_PER_HOUR,
            reserve_floor=config.RESERVE_FLOOR,
            shift_minutes=DEFAULT_SHIFT_MINUTES,
        )
        after_params = _parse_whatif_params(body)
        # the "before" replay uses the live floor's racks and trolley homes;
        # the "after" replay follows the active layout's pattern, exactly
        # like the page's proposed-floor drawing
        before_placement = None
        if store.racks and store.trolleys:
            first_rack = next(iter(store.racks.values()))
            before_placement = {
                "racks": store.racks_payload(),
                "trolley_homes": {t.id: (t.x, t.y) for t in store.trolleys.values()},
                "floor": dict(store.floor),
            }
            rack_w, rack_h = float(first_rack.w), float(first_rack.h)
        else:
            rack_w, rack_h = 46.0, 16.0
        layout_name = store.layout_payload().get("name", "side")
        after_placement = proposed_placement(
            store.floor["w"],
            store.floor["h"],
            "aisle" if layout_name == "aisle" else "side",
            after_params.racks,
            after_params.trolleys,
            rack_w,
            rack_h,
        )
        before, timeline_before = simulate_with_timeline(before_params, placement=before_placement)
        after, timeline_after = simulate_with_timeline(after_params, placement=after_placement)
        deltas = {k: round(after[k] - before[k], 1) for k in WHATIF_METRIC_KEYS}
        response = {
            "before_params": asdict(before_params),
            "after_params": asdict(after_params),
            "before": before,
            "after": after,
            "deltas": deltas,
            "timeline_before": timeline_before,
            "timeline_after": timeline_after,
        }
        if with_explain:
            explanation, source = await asyncio.to_thread(
                explain.explain_whatif, asdict(before_params), asdict(after_params), before, after
            )
            response["explain"] = explanation
            response["source"] = source
        return response

    @app.post("/whatif/explain")
    async def whatif_explain(request: Request, body: dict) -> dict:
        """The plain-language what-if explanation on its own: takes the two
        parameter sets and metric dicts a POST /whatif?explain=0 returned and
        returns {"explain", "source"} (AI-backed when configured, rule-based
        otherwise). The page calls this while the replay is already running."""
        explanation, source = await asyncio.to_thread(
            explain.explain_whatif,
            body.get("before_params", {}),
            body.get("after_params", {}),
            body.get("before", {}),
            body.get("after", {}),
        )
        return {"explain": explanation, "source": source}

