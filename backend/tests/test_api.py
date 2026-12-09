"""Task 7: API, WebSocket and simulator tests (updated for the rack model)."""

import hashlib

import cv2
import numpy as np
import pytest
from dataclasses import asdict

from fastapi.testclient import TestClient

from backend.app import config, layouts
from backend.app.main import create_app, tick
from backend.app.models import Observation, StrategyPlan, Task
from backend.app.store import Store
from sim.simulator import SCENARIO_END_S, DemoRun


@pytest.fixture(autouse=True)
def _no_seeded_inventory(monkeypatch):
    """These tests control the exact carton set (camera observations and
    scripted scenario): the opening inventory stays off."""
    monkeypatch.setattr(config, "SEED_DEMO_INVENTORY", False)


def make_client(tmp_path):
    store = Store(str(tmp_path / "api-test.db"))
    app = create_app(store=store, run_tick_loop=False)
    client = TestClient(app)
    return client, store


def obs(marker_id, x, y, ts, source="cctv", **kw):
    return asdict(Observation(ts=ts, marker_id=marker_id, x=x, y=y, conf=1.0, source=source, **kw))


# Rack A stack positions (all within RACK_RADIUS_CM of the layout-0 position
# read from backend/app/layouts.py: RACK-A is the pick face on the side layout)
_RACKS_0 = {r["id"]: r for r in layouts.LAYOUTS[0]["racks"]}
_RACK_A_0 = _RACKS_0["RACK-A"]
RACK_A_STACK = [
    (_RACK_A_0["x"] + dx, _RACK_A_0["y"] + dy)
    for dx, dy in ((-3.0, 0.5), (-1.0, 0.5), (1.0, 0.5), (3.0, 0.5), (-3.0, 3.5), (-1.0, 3.5))
]


def test_post_observations_updates_state(tmp_path):
    client, _store = make_client(tmp_path)
    # T1 is created parked at home by the startup layout; observe it well
    # away from home so it shows up as moving
    home_x, home_y = layouts.LAYOUTS[0]["trolley_home"]["T1"]
    x, y = home_x + 25.0, home_y + 30.0
    with client:
        r = client.post(
            "/observations",
            json=[obs(10, x, y, 100.0), obs(10, x, y, 101.0)],
        )
        assert r.status_code == 200
        state = client.get("/state").json()
    assert len(state["trolleys"]) == 1
    t1 = state["trolleys"][0]
    assert t1["id"] == "T1"
    assert t1["x"] == x
    assert t1["y"] == y
    assert t1["status"] == "moving"
    assert "zone" not in t1
    assert {r["id"] for r in state["racks"]} == {"RACK-A", "RACK-B"}
    assert "zones" not in state


def test_websocket_sends_snapshot_first(tmp_path):
    client, _store = make_client(tmp_path)
    with client:
        with client.websocket_connect("/ws") as ws:
            msg = ws.receive_json()
    assert msg["type"] == "snapshot"
    for key in ("racks", "trolleys", "cartons", "alerts", "tasks"):
        assert key in msg


def test_task_accept_and_done(tmp_path):
    client, store = make_client(tmp_path)
    store.tasks["task-1"] = Task(
        id="task-1", ts=0.0, kind="fetch", sku="MILO-24", qty=8, src="T3", dst="RACK-A"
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
        id="task-2", ts=0.0, kind="fetch", sku="MILO-24", qty=8, src="T3", dst="RACK-A"
    )
    with client:
        client.post("/observations", json=[obs(12, 12.0, 20.0, 0.0)])  # creates T3
        client.post("/tasks/task-2/accept")
        r = client.post("/trolleys/T3/button")
        assert r.status_code == 200
        assert r.json()["done"] is True
    assert store.tasks["task-2"].status == "done"


def test_scale_floors_visible_counts_for_missing(tmp_path, monkeypatch):
    # camera-driven mode (scan demo mode never fires missing detection)
    monkeypatch.setattr(config, "CARTON_MOVES_FROM_CAMERA", True)
    """Task 11: the load cell under Rack A floors visible_counts["RACK-A"].
    A carton hidden under a stack (camera sees only the top one) is not
    flagged missing while the scale still weighs 2 cartons; when the weight
    drops to 1 carton, missing detection fires."""
    assert config.CARTON_GRAMS["MILO-24"] == 100  # default 100 g per carton
    client, store = make_client(tmp_path)
    with client:
        # two MILO cartons on Rack A, both seen at t=0 and t=1
        client.post(
            "/observations",
            json=[obs(101, *RACK_A_STACK[0], 0.0), obs(102, *RACK_A_STACK[1], 0.0)],
        )
        client.post(
            "/observations",
            json=[obs(102, *RACK_A_STACK[1], 1.0), obs(101, *RACK_A_STACK[0], 1.0)],
        )
        # from t=2 the camera only sees the top carton (102); 101 is hidden
        for t in range(2, 21):
            client.post("/observations", json=[obs(102, *RACK_A_STACK[1], float(t))])
        # the load cell still reads 2 cartons of 100 g
        r = client.post("/scale", json={"location": "RACK-A", "sku": "MILO-24", "grams": 200})
        assert r.status_code == 200
        assert r.json() == {"ok": True, "count": 2}
        tick(store, 20.0)
        assert not any(a.kind == "missing" for a in store.alerts)
        # the bottom carton is removed: the scale reads 1 carton
        client.post("/scale", json={"location": "RACK-A", "sku": "MILO-24", "grams": 100})
        tick(store, 21.0)
    missing = [a for a in store.alerts if a.kind == "missing"]
    assert len(missing) == 1
    assert missing[0].text == "1 × MILO-24 missing from Rack A near Rack A"
    assert missing[0].location == "RACK-A"


def test_scale_ignores_unknown_sku_and_malformed_posts(tmp_path):
    """A scale post without grams/sku/location only logs; it must not set a
    count floor (a floor of 0 would flag every Rack A carton missing)."""
    client, store = make_client(tmp_path)
    with client:
        r = client.post("/scale", json={"location": "RACK-A", "sku": "MILO-24"})
        r2 = client.post("/scale", json={"location": "RACK-A", "sku": "NOPE-1", "grams": 500})
    assert r.json() == {"ok": True, "count": None}
    assert r2.json() == {"ok": True, "count": 0}  # unknown sku leaves floor untouched
    assert "RACK-A" not in store.scale_counts


def test_trolley_task_endpoint_is_small(tmp_path):
    client, _store = make_client(tmp_path)
    with client:
        client.post("/observations", json=[obs(10, 60.0, 40.0, 0.0)])
        r = client.get("/trolleys/T1/task")
        assert r.status_code == 200
        assert r.json() == {"task_id": None, "status": None}
        assert client.get("/trolleys/T9/task").status_code == 404


def test_whatif_rejects_bad_params(tmp_path):
    client, _store = make_client(tmp_path)
    with client:
        assert client.post("/whatif", json={"trolleys": 9}).status_code == 422
        assert client.post("/whatif", json={"racks": 0}).status_code == 422
        assert client.post("/whatif", json={"cameras": "two"}).status_code == 422
        r = client.post("/whatif", json={})
        assert r.status_code == 200
        assert r.json()["after_params"]["shift_minutes"] == 60  # default


def test_whatif_more_trolleys_never_worse_wait(tmp_path):
    """Task 9b: response shape, and adding trolleys must not make the
    average pick wait worse."""
    client, _store = make_client(tmp_path)
    with client:
        r = client.post("/whatif", json={"trolleys": 1, "shift_minutes": 30})
        assert r.status_code == 200
        base = r.json()
        r = client.post("/whatif", json={"trolleys": 6, "shift_minutes": 30})
        assert r.status_code == 200
        more = r.json()
    for body in (base, more):
        for key in ("before", "after", "deltas", "explain"):
            assert key in body
        for key in (
            "stockouts",
            "avg_wait_s",
            "trolley_utilisation_pct",
            "replenishment_trips",
            "missed_detections",
        ):
            assert key in body["before"] and key in body["after"] and key in body["deltas"]
        assert body["before"]["detection_coverage"] == 0.5  # 1 camera
        assert isinstance(body["explain"], str) and body["explain"]
    assert more["after"]["avg_wait_s"] <= base["after"]["avg_wait_s"]


def test_whatif_returns_timelines(tmp_path):
    """POST /whatif also returns replay timelines for both runs, backward
    compatible with the existing metric fields."""
    client, store = make_client(tmp_path)
    with client:
        r = client.post("/whatif", json={"shift_minutes": 60})
        assert r.status_code == 200
        body = r.json()
    for key in ("before_params", "after_params", "before", "after", "deltas", "explain"):
        assert key in body  # the existing fields are untouched
    live_rack_ids = set(store.racks.keys())
    live_floor = dict(store.floor)
    for tl_key, metrics_key in (("timeline_before", "before"), ("timeline_after", "after")):
        tl = body[tl_key]
        assert tl["shift_minutes"] == 60
        assert len(tl["samples"]) <= 121
        assert tl["samples"][0]["t_s"] == 0
        assert tl["racks"] and {"id", "x", "y", "w", "h"} <= set(tl["racks"][0])
        assert tl["reserve_floor"] == config.RESERVE_FLOOR
        if tl_key == "timeline_before":
            # the before replay runs on the live floor and its racks
            assert tl["floor"] == live_floor
            assert {r["id"] for r in tl["racks"]} == live_rack_ids
        else:
            assert tl["floor"]["w"] >= live_floor["w"]
        final = tl["samples"][-1]
        # the replay counters converge on the run's real metrics
        assert final["counters"]["stockouts"] == body[metrics_key]["stockouts"]
        assert final["counters"]["avg_wait_s"] == body[metrics_key]["avg_wait_s"]
        for sample in tl["samples"]:
            for tr in sample["trolleys"]:
                assert tr["state"] in ("idle", "to_rack", "loaded", "returning")
            for e in sample["events"]:
                assert e["kind"] in ("pick", "replenish", "stockout", "missed_detection")
                assert e["rack"] in live_rack_ids


def test_whatif_fast_mode_skips_explain(tmp_path):
    """?explain=0 returns the metrics and timelines fast (no AI text); the
    explanation comes separately from POST /whatif/explain. The default
    (no flag) keeps returning "explain" for backward compatibility."""
    client, _store = make_client(tmp_path)
    with client:
        r = client.post("/whatif?explain=0", json={"trolleys": 2, "shift_minutes": 30})
        assert r.status_code == 200
        body = r.json()
        assert "explain" not in body and "source" not in body
        for key in ("before", "after", "deltas", "timeline_before", "timeline_after"):
            assert key in body
        expl = client.post(
            "/whatif/explain",
            json={
                "before_params": body["before_params"],
                "after_params": body["after_params"],
                "before": body["before"],
                "after": body["after"],
            },
        )
        assert expl.status_code == 200
        explained = expl.json()
        plain = client.post("/whatif", json={"shift_minutes": 30})
    assert isinstance(explained["explain"], str) and explained["explain"]
    assert isinstance(explained["source"], str) and explained["source"]
    assert isinstance(plain.json()["explain"], str) and plain.json()["explain"]


def test_floor_from_worker_exposed_in_state(tmp_path):
    """The store starts on layout 0 (backend/app/layouts.py): the floor size
    comes from the layout; POST /floor can still override it manually; /state
    and the WS snapshot expose it."""
    client, store = make_client(tmp_path)
    with client:
        assert client.get("/state").json()["floor"] == dict(layouts.LAYOUTS[0]["floor"])
        r = client.post("/floor", json={"w": 115.2, "h": 64.8})
        assert r.status_code == 200
        assert client.get("/state").json()["floor"] == {"w": 115.2, "h": 64.8}
        # malformed posts are rejected, floor unchanged
        assert client.post("/floor", json={"w": 1}).status_code == 422
        with client.websocket_connect("/ws") as ws:
            msg = ws.receive_json()
    assert store.floor == {"w": 115.2, "h": 64.8}
    assert msg["floor"] == {"w": 115.2, "h": 64.8}


def _park_and_load_six(client):
    """T1 parked below the Rack A stack (layout 0, position from
    backend/app/layouts.py); 6 MILO on the rack; load at t=20/21."""
    park_x, park_y = _RACK_A_0["x"], _RACK_A_0["y"] + 11.5  # 9 cm clear of the stack
    opening = [obs(10, park_x, park_y, 0.0)]
    opening += [obs(100 + i, x, y, 0.0) for i, (x, y) in enumerate(RACK_A_STACK)]
    client.post("/observations", json=opening)
    for t in range(1, 20):
        batch = [obs(10, park_x, park_y, float(t))]
        batch += [obs(100 + i, x, y, float(t)) for i, (x, y) in enumerate(RACK_A_STACK)]
        client.post("/observations", json=batch)
    load = [obs(10, park_x, park_y, 20.0)]
    load += [obs(100 + i, park_x + dx, park_y + dy, 20.0) for i, (dx, dy) in enumerate([(1, 1), (-1, 1), (1, -1), (-1, -1), (2.5, 0), (-2.5, 0)])]
    client.post("/observations", json=load)
    load = [obs(10, park_x, park_y, 21.0)]
    load += [obs(100 + i, park_x + dx, park_y + dy, 21.0) for i, (dx, dy) in enumerate([(1, 1), (-1, 1), (1, -1), (-1, -1), (2.5, 0), (-2.5, 0)])]
    client.post("/observations", json=load)


def test_wave_suppresses_runout_alert(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "CARTON_MOVES_FROM_CAMERA", True)
    """Review Focus 4 end-to-end: picks inside a logged wave raise no run-out
    alert and no auto-applied tasks."""
    client, store = make_client(tmp_path)
    with client:
        _park_and_load_six(client)
        r = client.post(
            "/waves",
            json={"start_ts": 0.0, "end_ts": 1000.0, "sku": "MILO-24", "location": "RACK-A"},
        )
        assert r.status_code == 200
        tick(store, 21.0)
    assert not any(a.kind == "runout" for a in store.alerts)
    assert not any(t.kind == "reorder" for t in store.tasks.values())


def test_picks_raise_runout_and_auto_apply_reorder(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "CARTON_MOVES_FROM_CAMERA", True)
    """Same story without a wave: runout alert + TALLY_AUTO_APPLY creates the
    plan's fetch and reorder tasks."""
    client, store = make_client(tmp_path)
    with client:
        _park_and_load_six(client)
        tick(store, 21.0)
    runouts = [a for a in store.alerts if a.kind == "runout"]
    assert len(runouts) == 1
    assert "MILO-24" in runouts[0].text
    assert "Rack A" in runouts[0].text
    assert runouts[0].location == "RACK-A"
    reorders = [t for t in store.tasks.values() if t.kind == "reorder"]
    assert len(reorders) == 1
    assert reorders[0].sku == "MILO-24"
    # shortfall 18: idle T1 near Rack A holds the 6 picked MILO -> fetch 6,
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
                Task(id="fetch:MILO-24:T3->RACK-A", ts=0.0, kind="fetch", sku="MILO-24",
                     qty=8, src="T3", dst="RACK-A")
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


def test_search_finds_trolley_and_rack_rows(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "CARTON_MOVES_FROM_CAMERA", True)
    client, store = make_client(tmp_path)
    with client:
        # idle T3 holding 2 MILO; 3 MILO parked on Rack A
        obs_list = [obs(12, 30.0, 50.0, 0.0), obs(106, 31.0, 51.0, 0.0), obs(107, 29.0, 49.0, 0.0)]
        obs_list += [obs(100 + i, x, y, 0.0) for i, (x, y) in enumerate(RACK_A_STACK[:3])]
        client.post("/observations", json=obs_list)
        for t in range(1, 21):
            batch = [obs(12, 30.0, 50.0, float(t)), obs(106, 31.0, 51.0, float(t)), obs(107, 29.0, 49.0, float(t))]
            batch += [obs(100 + i, x, y, float(t)) for i, (x, y) in enumerate(RACK_A_STACK[:3])]
            client.post("/observations", json=batch)
        r = client.get("/search", params={"sku": "MILO-24"})
        body = r.json()
    rows = body["results"]
    assert rows[0]["kind"] == "trolley" and rows[0]["location"] == "T3"
    assert rows[0]["qty"] == 2
    rack_rows = [r for r in rows if r["kind"] == "rack"]
    assert len(rack_rows) == 1
    assert rack_rows[0]["location"] == "RACK-A"
    assert rack_rows[0]["qty"] == 3
    assert (rack_rows[0]["x"], rack_rows[0]["y"]) == (_RACK_A_0["x"], _RACK_A_0["y"])


def test_cancel_task(tmp_path):
    client, store = make_client(tmp_path)
    store.tasks["task-9"] = Task(
        id="task-9", ts=0.0, kind="move", sku="MILO-24", qty=5, src="RACK-B", dst="RACK-A"
    )
    with client:
        r = client.post("/tasks/task-9/cancel")
        assert r.status_code == 200
        assert r.json()["status"] == "cancelled"
    assert store.tasks["task-9"].status == "cancelled"


def test_create_check_task(tmp_path):
    client, store = make_client(tmp_path)
    with client:
        r = client.post("/tasks", json={"kind": "check", "src": "T2", "dst": "T2"})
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
            marker_id=140 + i, sku="COKE-24", location="RACK-A", x=44.0, y=12.0,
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
            data={"location": "RACK-A"},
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
            data={"location": "RACK-A"},
            files={"photo": ("handover.png", png_bytes, "image/png")},
        )
    assert r.status_code == 200
    body = r.json()
    assert body["count"] == 1
    assert body["marker_ids"] == [105]
    assert body["photo_sha256"] == hashlib.sha256(png_bytes).hexdigest()


def test_tick_flags_missing_carton(tmp_path, monkeypatch):
    """A carton that stops being seen while its location count drops goes missing."""
    monkeypatch.setattr(config, "CARTON_MOVES_FROM_CAMERA", True)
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
    assert alert.text == "1 × MILO-24 missing from T1"
    assert alert.rm_at_risk == 96.0


def test_silent_feed_pauses_missing_detection(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "CARTON_MOVES_FROM_CAMERA", True)
    """Bug fix: when the camera feed stops entirely (no observations), visible
    counts drop to 0 and every carton would be flagged missing. Missing
    detection must pause while the feed is silent (> LAST_SEEN_AMBER_S), so
    after 5 min of silence only the genuinely missing alert(s) remain."""
    client, store = make_client(tmp_path)
    with client:
        # T1 parked with two cartons; 101 stops being seen at t=10 while the
        # feed keeps posting -> genuinely missing, flagged at t=25.
        client.post(
            "/observations",
            json=[
                obs(10, 60.0, 40.0, 0.0),
                obs(101, 61.0, 41.0, 0.0),
                obs(102, 59.0, 39.0, 0.0),
            ],
        )
        for t in range(1, 26):
            batch = [obs(10, 60.0, 40.0, float(t)), obs(102, 59.0, 39.0, float(t))]
            if t < 10:
                batch.append(obs(101, 61.0, 41.0, float(t)))
            client.post("/observations", json=batch)
            tick(store, float(t))
        missing = [a for a in store.alerts if a.kind == "missing"]
        assert len(missing) == 1
        assert missing[0].text == "1 × MILO-24 missing from T1"
        # the feed stops: 5 min of fake time, ticks only, no observations
        for t in range(26, 326):
            tick(store, float(t))
    missing = [a for a in store.alerts if a.kind == "missing"]
    assert len(missing) == 1  # only the genuine one, no feed-silence artefacts
    assert missing[0].text == "1 × MILO-24 missing from T1"
    assert store.cartons[101].missing is True
    assert store.cartons[102].missing is False


def test_silent_feed_clears_alerts_raised_after_the_last_observation(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "CARTON_MOVES_FROM_CAMERA", True)
    """Missing alerts raised after the last cctv observation were only raised
    because the feed went silent; once silence is detected they are cleared
    (and re-raised if the feed resumes and the carton is still gone)."""
    client, store = make_client(tmp_path)
    with client:
        # 101 leaves the scene at t=8; the feed keeps posting until t=20.
        client.post(
            "/observations",
            json=[
                obs(10, 60.0, 40.0, 0.0),
                obs(101, 61.0, 41.0, 0.0),
                obs(102, 59.0, 39.0, 0.0),
            ],
        )
        for t in range(1, 21):
            batch = [obs(10, 60.0, 40.0, float(t)), obs(102, 59.0, 39.0, float(t))]
            if t < 8:
                batch.append(obs(101, 61.0, 41.0, float(t)))
            client.post("/observations", json=batch)
            tick(store, float(t))
        assert not any(a.kind == "missing" for a in store.alerts)
        # t=23: 101 unseen 15 s -> flagged while the feed is already silent
        # (last observation t=20); the tick cannot know that yet.
        tick(store, 23.0)
        assert [a.kind for a in store.alerts if a.kind == "missing"] == ["missing"]
        # t=31: silence (23 s > LAST_SEEN_AMBER_S) detected -> artefact cleared
        tick(store, 31.0)
        assert not any(a.kind == "missing" for a in store.alerts)
        assert store.cartons[101].missing is False
        assert store.cartons[102].missing is False
        # the feed resumes at t=35: 101 is still gone -> flagged again
        client.post("/observations", json=[obs(10, 60.0, 40.0, 35.0), obs(102, 59.0, 39.0, 35.0)])
        tick(store, 35.0)
    missing = [a for a in store.alerts if a.kind == "missing"]
    assert len(missing) == 1
    assert missing[0].text == "1 × MILO-24 missing from T1"
    assert store.cartons[101].missing is True


def test_demo_scenario_end_state(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "CARTON_MOVES_FROM_CAMERA", True)
    """The scripted demo must end (Day-2 verify) with:
    Rack A keeping 3 MILO after the pick spike (runout reads "in 5 min");
    T1 rolling away with the 6 picked MILO; T3 idle with 8 MILO; one missing
    alert from T2 near Rack A; a stalled-T2 delay alert; a move task
    RACK-B -> RACK-A covering the first shortfall; a fetch task T3 -> RACK-A
    once T3 parks; a check task for T2; no reorder needed."""
    client, store = make_client(tmp_path)
    with client:
        run = DemoRun()
        for t in range(0, SCENARIO_END_S + 1):
            batch = run.observe(float(t))
            r = client.post("/observations", json=[asdict(o) for o in batch])
            assert r.status_code == 200
            tick(store, float(t))
        state = client.get("/state").json()

    # racks come from the startup layout 0 ("side", backend/app/layouts.py)
    racks = {r["id"]: r for r in state["racks"]}
    for rid in ("RACK-A", "RACK-B"):
        want = _RACKS_0[rid]
        assert (racks[rid]["x"], racks[rid]["y"]) == (want["x"], want["y"])
    assert racks["RACK-A"]["levels"] == 4

    by_id = {t["id"]: t for t in state["trolleys"]}
    t3 = by_id["T3"]
    assert t3["status"] == "idle"
    assert t3["contents"] == {"MILO-24": 8}
    t1 = by_id["T1"]
    assert t1["status"] == "moving"  # still rolling away at the end
    assert t1["contents"] == {"MILO-24": 6}

    alerts = state["alerts"]
    # no zone words anywhere in alert copy
    zone_words = ("RESERVE", "FORWARD", "AISLE", "STAGING", "DISPATCH")
    assert not any(w in a["text"] for a in alerts for w in zone_words)

    missing = [a for a in alerts if a["kind"] == "missing"]
    assert len(missing) == 1
    assert missing[0]["text"] == "1 × MILO-24 missing from T2 near Rack A"
    assert missing[0]["rm_at_risk"] == 96.0

    runouts = [a for a in alerts if a["kind"] == "runout"]
    assert len(runouts) == 1
    assert "MILO-24" in runouts[0]["text"]
    assert "Rack A" in runouts[0]["text"]
    assert runouts[0]["location"] == "RACK-A"

    # exactly one stalled-T2 delay alert despite the ticks in the stalled state
    delay_alerts = [a for a in alerts if a["kind"] == "delay"]
    assert len(delay_alerts) == 1
    assert "T2" in delay_alerts[0]["text"]
    assert "Rack A" in delay_alerts[0]["text"]

    # the pick spike left 3 MILO on Rack A, not 0
    rack_a_cartons = [c for c in state["cartons"] if c["location"] == "RACK-A"]
    assert len(rack_a_cartons) == 3

    # the strategy auto-applied move RACK-B -> RACK-A for the first shortfall,
    # then fetch T3 -> RACK-A once T3 parked; no reorder was needed
    moves = [
        t
        for t in state["tasks"]
        if t["kind"] == "move" and t["src"] == "RACK-B" and t["dst"] == "RACK-A"
    ]
    assert len(moves) == 1
    assert moves[0]["sku"] == "MILO-24"
    assert moves[0]["qty"] == 7
    assert moves[0]["status"] == "open"
    fetches = [
        t
        for t in state["tasks"]
        if t["kind"] == "fetch" and t["src"] == "T3" and t["dst"] == "RACK-A"
    ]
    assert len(fetches) == 1
    assert fetches[0]["sku"] == "MILO-24"
    assert fetches[0]["qty"] == 8
    assert fetches[0]["status"] == "open"
    assert any(t["kind"] == "check" and t["src"] == "T2" for t in state["tasks"])
    assert not any(t["kind"] == "reorder" for t in state["tasks"])
