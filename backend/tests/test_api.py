"""Task 7: API, WebSocket and simulator tests (written before implementation)."""

import hashlib

import cv2
import numpy as np
from dataclasses import asdict

import pytest
from fastapi.testclient import TestClient

from backend.app.main import create_app, tick
from backend.app.models import Observation, Task
from backend.app.store import Store
from sim.simulator import SCENARIO_END_S, DemoRun


def make_client(tmp_path):
    store = Store(str(tmp_path / "api-test.db"))
    app = create_app(store=store, run_tick_loop=False)
    client = TestClient(app)
    return client, store


def obs(marker_id, x, y, ts, source="cctv", **kw):
    return asdict(Observation(ts=ts, marker_id=marker_id, x=x, y=y, conf=1.0, source=source, **kw))


def test_post_observations_updates_state(tmp_path):
    client, _store = make_client(tmp_path)
    with client:
        r = client.post(
            "/observations",
            json=[obs(10, 60.0, 40.0, 100.0), obs(10, 60.0, 40.0, 101.0)],
        )
        assert r.status_code == 200
        state = client.get("/state").json()
    assert len(state["trolleys"]) == 1
    t1 = state["trolleys"][0]
    assert t1["id"] == "T1"
    assert t1["x"] == 60.0
    assert t1["y"] == 40.0
    assert t1["zone"] == "AISLE"


def test_websocket_sends_snapshot_first(tmp_path):
    client, _store = make_client(tmp_path)
    with client:
        with client.websocket_connect("/ws") as ws:
            msg = ws.receive_json()
    assert msg["type"] == "snapshot"
    for key in ("trolleys", "cartons", "alerts", "tasks"):
        assert key in msg


def test_task_accept_and_done(tmp_path):
    client, store = make_client(tmp_path)
    store.tasks["task-1"] = Task(
        id="task-1", ts=0.0, kind="fetch", sku="MILO-24", qty=8, src="T3", dst="FORWARD"
    )
    with client:
        r = client.post("/tasks/task-1/accept")
        assert r.status_code == 200
        assert r.json()["status"] == "accepted"
        r = client.post("/tasks/task-1/done")
        assert r.status_code == 200
        assert r.json()["status"] == "done"
        state = client.get("/state").json()
    assert state["tasks"][0]["status"] == "done"


def test_trolley_button_completes_accepted_task(tmp_path):
    client, store = make_client(tmp_path)
    store.tasks["task-2"] = Task(
        id="task-2", ts=0.0, kind="fetch", sku="MILO-24", qty=8, src="T3", dst="FORWARD"
    )
    with client:
        client.post("/observations", json=[obs(12, 12.0, 20.0, 0.0)])  # creates T3
        client.post("/tasks/task-2/accept")
        r = client.post("/trolleys/T3/button")
        assert r.status_code == 200
        assert r.json()["done"] is True
    assert store.tasks["task-2"].status == "done"


def test_trolley_task_endpoint_is_small(tmp_path):
    client, _store = make_client(tmp_path)
    with client:
        client.post("/observations", json=[obs(10, 60.0, 40.0, 0.0)])
        r = client.get("/trolleys/T1/task")
        assert r.status_code == 200
        assert r.json() == {"task_id": None, "status": None}
        assert client.get("/trolleys/T9/task").status_code == 404


def test_routes_for_later_tasks_return_501(tmp_path):
    client, _store = make_client(tmp_path)
    with client:
        assert client.get("/search", params={"sku": "MILO-24"}).status_code == 501
        assert client.get("/strategy").status_code == 501
        assert client.post("/strategy/apply").status_code == 501
        assert client.post("/whatif", json={"preset": "raya_promo"}).status_code == 501
        assert client.post("/waves", json={"start_ts": 0, "end_ts": 1, "sku": "MILO-24", "location": "FORWARD"}).status_code == 501


def test_handover_counts_markers_and_hashes_photo(tmp_path):
    client, _store = make_client(tmp_path)
    dictionary = cv2.aruco.getPredefinedDictionary(cv2.aruco.DICT_4X4_250)
    image = cv2.aruco.generateImageMarker(dictionary, 105, 200)
    # real photos show the marker with a white quiet zone around it
    image = cv2.copyMakeBorder(image, 40, 40, 40, 40, cv2.BORDER_CONSTANT, value=255)
    ok, buf = cv2.imencode(".png", image)
    assert ok
    png_bytes = buf.tobytes()
    with client:
        r = client.post(
            "/handovers",
            data={"location": "STAGING"},
            files={"photo": ("handover.png", png_bytes, "image/png")},
        )
    assert r.status_code == 200
    body = r.json()
    assert body["count"] == 1
    assert body["marker_ids"] == [105]
    assert body["photo_sha256"] == hashlib.sha256(png_bytes).hexdigest()


def test_tick_flags_missing_carton(tmp_path):
    """A carton that stops being seen while its location count drops goes missing."""
    client, store = make_client(tmp_path)
    with client:
        # T1 at (60,40) with two cartons on it.
        client.post(
            "/observations",
            json=[
                obs(10, 60.0, 40.0, 0.0),
                obs(101, 61.0, 41.0, 0.0),
                obs(102, 59.0, 39.0, 0.0),
            ],
        )
        # carton 101 is seen for the last time at t=10; 102 keeps being seen.
        for t in range(1, 11):
            batch = [obs(10, 60.0, 40.0, float(t)), obs(102, 59.0, 39.0, float(t))]
            if t < 10:
                batch.append(obs(101, 61.0, 41.0, float(t)))
            client.post("/observations", json=batch)
            tick(store, float(t))
        assert len(store.alerts) == 0
        # t=25: 101 unseen for 15 s, visible count at T1 dropped to 1.
        client.post("/observations", json=[obs(10, 60.0, 40.0, 25.0), obs(102, 59.0, 39.0, 25.0)])
        tick(store, 25.0)
    assert len(store.alerts) == 1
    alert = store.alerts[0]
    assert alert.kind == "missing"
    assert "T1" in alert.text
    assert alert.rm_at_risk == 96.0


def test_demo_scenario_end_state(tmp_path):
    """The scripted demo must end with T3 idle in RESERVE holding 8 MILO-24
    and exactly one missing alert for a carton from T2 (Task 7 Step 5)."""
    client, store = make_client(tmp_path)
    with client:
        run = DemoRun()
        for t in range(0, SCENARIO_END_S + 1):
            batch = run.observe(float(t))
            r = client.post("/observations", json=[asdict(o) for o in batch])
            assert r.status_code == 200
            tick(store, float(t))
        state = client.get("/state").json()

    by_id = {t["id"]: t for t in state["trolleys"]}
    t3 = by_id["T3"]
    assert t3["status"] == "idle"
    assert t3["zone"] == "RESERVE"
    assert t3["contents"] == {"MILO-24": 8}

    alerts = state["alerts"]
    assert len(alerts) == 1
    alert = alerts[0]
    assert alert["kind"] == "missing"
    assert "T2" in alert["text"]
    assert alert["rm_at_risk"] == 96.0

    # The rest of the story holds too: FORWARD was drained by the pick spike.
    forward_cartons = [c for c in state["cartons"] if c["location"] == "FORWARD"]
    assert forward_cartons == []
