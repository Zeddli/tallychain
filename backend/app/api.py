"""FastAPI routes + WebSocket broadcast.

Task 7 build order: only modules that exist are wired into the tick; routes
for later tasks (/search, /strategy, /strategy/apply, /whatif, /waves) return
HTTP 501 until their task adds them.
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
    Request,
    UploadFile,
    WebSocket,
    WebSocketDisconnect,
)

from backend.app import config
from backend.app.models import Observation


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
        "trolleys": [asdict(t) for t in store.trolleys.values()],
        "cartons": [asdict(c) for c in store.cartons.values()],
        "alerts": [asdict(a) for a in store.alerts],
        "tasks": [asdict(t) for t in store.tasks.values()],
        "zones": config.ZONES,
    }


_ARUCO_DICT = cv2.aruco.getPredefinedDictionary(cv2.aruco.DICT_4X4_250)
_DETECTOR = cv2.aruco.ArucoDetector(_ARUCO_DICT)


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
        request.app.state.store.log_event(
            "handover",
            {"ts": time.time(), "location": location, "photo_sha256": sha, "count": len(marker_ids)},
        )
        return {"count": len(marker_ids), "marker_ids": marker_ids, "photo_sha256": sha}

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
        request.app.state.store.log_event("scale", {"ts": time.time(), **body})
        return {"ok": True}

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

    @app.get("/state")
    async def get_state(request: Request) -> dict:
        store = request.app.state.store
        return {
            "trolleys": [asdict(t) for t in store.trolleys.values()],
            "cartons": [asdict(c) for c in store.cartons.values()],
            "alerts": [asdict(a) for a in store.alerts],
            "tasks": [asdict(t) for t in store.tasks.values()],
            "zones": config.ZONES,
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

    # ---- routes for later tasks: wired by Task 5, 6, 6b and 9b ----

    @app.get("/search")
    async def search(sku: str) -> dict:
        raise HTTPException(status_code=501, detail="search arrives with Task 6")

    @app.get("/strategy")
    async def get_strategy() -> dict:
        raise HTTPException(status_code=501, detail="strategy arrives with Task 6b")

    @app.post("/strategy/apply")
    async def apply_strategy() -> dict:
        raise HTTPException(status_code=501, detail="strategy arrives with Task 6b")

    @app.post("/whatif")
    async def whatif(body: dict) -> dict:
        raise HTTPException(status_code=501, detail="what-if arrives with Task 9b")

    @app.post("/waves")
    async def post_wave(wave: dict) -> dict:
        raise HTTPException(status_code=501, detail="pick waves arrive with Task 5")

