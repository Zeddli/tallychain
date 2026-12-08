"""Task 7: API, WebSocket and simulator tests (written before implementation)."""

import hashlib

import cv2
import numpy as np
from dataclasses import asdict

import pytest
from fastapi.testclient import TestClient

from backend.app.main import create_app, tick
from backend.app.models import Observation, StrategyPlan, Task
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


def test_whatif_still_501_until_task_9b(tmp_path):
    client, _store = make_client(tmp_path)
    with client:
        assert client.post("/whatif", json={"preset": "raya_promo"}).status_code == 501


def test_wave_suppresses_runout_alert(tmp_path):
    """Review Focus 4 end-to-end: picks inside a logged wave raise no run-out
    alert and no auto-applied tasks."""
    client, store = make_client(tmp_path)
    with client:
        # T1 in FORWARD, 6 MILO parked beside it, then loaded onto T1.
        opening = [obs(10, 32.0, 36.0, 0.0)]
        opening += [obs(100 + i, 26.0, 6.0 + 4.0 * i, 0.0) for i in range(6)]
        client.post("/observations", json=opening)
        for t in range(1, 21):
            batch = [obs(10, 32.0, 36.0, float(t))]
            batch += [obs(100 + i, 26.0, 6.0 + 4.0 * i, float(t)) for i in range(6)]
            client.post("/observations", json=batch)
        r = client.post(
            "/waves",
            json={"start_ts": 0.0, "end_ts": 1000.0, "sku": "MILO-24", "location": "FORWARD"},
        )
        assert r.status_code == 200
        # cartons load onto T1 at t=20 (pending) and confirm at t=21 (picks)
        load = [obs(10, 33.0, 37.0, 20.0)]
        load += [obs(100 + i, 33.0, 37.0, 20.0) for i in range(6)]
        client.post("/observations", json=load)
        load = [obs(10, 33.0, 37.0, 21.0)]
        load += [obs(100 + i, 33.0, 37.0, 21.0) for i in range(6)]
        client.post("/observations", json=load)
        tick(store, 21.0)
    assert not any(a.kind == "runout" for a in store.alerts)
    assert not any(t.kind == "reorder" for t in store.tasks.values())


def test_picks_raise_runout_and_auto_apply_reorder(tmp_path):
    """Same story without a wave: runout alert + TALLY_AUTO_APPLY creates the
    plan's reorder task."""
    client, store = make_client(tmp_path)
    with client:
        opening = [obs(10, 32.0, 36.0, 0.0)]
        opening += [obs(100 + i, 26.0, 6.0 + 4.0 * i, 0.0) for i in range(6)]
        client.post("/observations", json=opening)
        for t in range(1, 21):
            batch = [obs(10, 32.0, 36.0, float(t))]
            batch += [obs(100 + i, 26.0, 6.0 + 4.0 * i, float(t)) for i in range(6)]
            client.post("/observations", json=batch)
        load = [obs(10, 33.0, 37.0, 20.0)]
        load += [obs(100 + i, 33.0, 37.0, 20.0) for i in range(6)]
        client.post("/observations", json=load)
        load = [obs(10, 33.0, 37.0, 21.0)]
        load += [obs(100 + i, 33.0, 37.0, 21.0) for i in range(6)]
        client.post("/observations", json=load)
        tick(store, 21.0)
    runouts = [a for a in store.alerts if a.kind == "runout"]
    assert len(runouts) == 1
    assert "MILO-24" in runouts[0].text
    assert runouts[0].location == "FORWARD"
    reorders = [t for t in store.tasks.values() if t.kind == "reorder"]
    assert len(reorders) == 1
    assert reorders[0].sku == "MILO-24"
    # shortfall 18: idle T1 in FORWARD holds the 6 picked MILO -> fetch 6,
    # then reorder the remaining 12
    assert reorders[0].qty == 12
    fetches = [t for t in store.tasks.values() if t.kind == "fetch"]
    assert len(fetches) == 1
    assert fetches[0].src == "T1"
    assert fetches[0].qty == 6
    assert reorders[0].status == "open"


def test_strategy_endpoints(tmp_path):
    client, store = make_client(tmp_path)
    with client:
        r = client.get("/strategy")
        assert r.status_code == 200
        assert r.json() == {"plan": None, "explain": ""}
        assert client.post("/strategy/apply").status_code == 404

        plan = StrategyPlan(
            ts=0.0,
            actions=[
                Task(id="fetch:MILO-24:T3->FORWARD", ts=0.0, kind="fetch", sku="MILO-24",
                     qty=8, src="T3", dst="FORWARD")
            ],
            reasons=["MILO-24 runs out in 4 min; fetch 8 from idle T3 instead of reordering"],
            score_before={"stockout_risk_min": 26.0, "rm_at_risk": 2496.0, "idle_loaded_trolleys": 0.0},
            score_after={"stockout_risk_min": 10.0, "rm_at_risk": 960.0, "idle_loaded_trolleys": 0.0},
        )
        store.current_plan = plan
        r = client.get("/strategy")
        body = r.json()
        assert body["plan"]["actions"][0]["src"] == "T3"
        assert "T3" in body["explain"]

        r = client.post("/strategy/apply")
        assert r.status_code == 200
        assert len(r.json()["created"]) == 1
        first = client.get("/state").json()["tasks"]
        assert len(first) == 1 and first[0]["status"] == "open"
        # applying again does not duplicate the open task
        client.post("/strategy/apply")
        assert len(client.get("/state").json()["tasks"]) == 1


def test_search_endpoint(tmp_path):
    client, _store = make_client(tmp_path)
    with client:
        client.post("/observations", json=[obs(12, 12.0, 20.0, 0.0)])
        r = client.get("/search", params={"sku": "MILO-24"})
        assert r.status_code == 200
        body = r.json()
        assert body["sku"] == "MILO-24"
        assert body["results"] == []


def test_cancel_task(tmp_path):
    client, store = make_client(tmp_path)
    store.tasks["task-9"] = Task(
        id="task-9", ts=0.0, kind="move", sku="MILO-24", qty=5, src="RESERVE", dst="FORWARD"
    )
    with client:
        r = client.post("/tasks/task-9/cancel")
        assert r.status_code == 200
        assert r.json()["status"] == "cancelled"
    assert store.tasks["task-9"].status == "cancelled"


def test_create_check_task(tmp_path):
    client, store = make_client(tmp_path)
    with client:
        r = client.post("/tasks", json={"kind": "check", "src": "T2", "dst": "AISLE"})
        assert r.status_code == 200
        body = r.json()
        assert body["kind"] == "check"
        assert body["status"] == "open"
        assert body["src"] == "T2"
        assert client.post("/tasks", json={"kind": "fetch"}).status_code == 422
    assert len(store.tasks) == 1


def test_handover_mismatch_creates_check_alert(tmp_path):
    client, store = make_client(tmp_path)
    from backend.app.models import CartonState

    for i in range(6):
        store.cartons[140 + i] = CartonState(
            marker_id=140 + i, sku="COKE-24", location="STAGING", x=90.0, y=40.0,
            last_seen_ts=0.0, missing=False,
        )
    dictionary = cv2.aruco.getPredefinedDictionary(cv2.aruco.DICT_4X4_250)
    image = cv2.aruco.generateImageMarker(dictionary, 105, 200)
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
    body = r.json()
    assert body["count"] == 1
    assert body["camera_count"] == 6
    assert body["match"] is False
    assert any(a.kind == "check" for a in store.alerts)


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
    """The scripted demo must end (Task 7 Step 5 + Day-2 verify) with:
    T3 idle in RESERVE holding 8 MILO-24; one missing alert for a carton from
    T2; a runout alert for MILO-24 at FORWARD; a fetch task T3 -> FORWARD;
    and a stalled-T2 delay alert."""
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
    missing = [a for a in alerts if a["kind"] == "missing"]
    assert len(missing) == 1
    assert "T2" in missing[0]["text"]
    assert missing[0]["rm_at_risk"] == 96.0

    # Day-2 state: runout for MILO-24 at FORWARD (DETTOL was drained too)
    runouts = [a for a in alerts if a["kind"] == "runout"]
    milo = [a for a in runouts if "MILO-24" in a["text"]]
    assert len(milo) == 1
    assert milo[0]["location"] == "FORWARD"
    assert any("DETTOL-12" in a["text"] for a in runouts)

    # exactly one stalled-T2 delay alert despite ~26 ticks in the stalled state
    delay_alerts = [a for a in alerts if a["kind"] == "delay"]
    assert len(delay_alerts) == 1
    assert "T2" in delay_alerts[0]["text"]

    # FORWARD was drained by the pick spike.
    forward_cartons = [c for c in state["cartons"] if c["location"] == "FORWARD"]
    assert forward_cartons == []

    # Day-2 state: the strategy auto-applied a fetch task T3 -> FORWARD
    fetches = [
        t
        for t in state["tasks"]
        if t["kind"] == "fetch" and t["src"] == "T3" and t["dst"] == "FORWARD"
    ]
    assert len(fetches) == 1
    assert fetches[0]["sku"] == "MILO-24"
    assert fetches[0]["qty"] == 8
    assert fetches[0]["status"] == "open"
    assert any(t["kind"] == "check" and t["src"] == "T2" for t in state["tasks"])
    assert any(t["kind"] == "reorder" and t["sku"] == "MILO-24" for t in state["tasks"])
