"""Opening inventory, shortage alerts and the replenishment plan (Hunyuan
explanation with a rule-based fallback; the HTTP call is mocked here)."""

import pytest
from fastapi.testclient import TestClient

from backend.app import config, explain
from backend.app.main import create_app, tick
from backend.app.store import Store


def make_store(tmp_path):
    store = Store(str(tmp_path / "repl-test.db"))
    store.apply_layout(0)
    return store


def make_client(tmp_path, seed=True, monkeypatch=None):
    store = make_store(tmp_path)
    app = create_app(store=store, run_tick_loop=False)
    if monkeypatch is not None:
        monkeypatch.setattr(config, "SEED_DEMO_INVENTORY", seed)
    if seed:
        store.seed_inventory()
    return TestClient(app), store


# ---- opening inventory ----


def test_seed_inventory_puts_the_pick_face_low_on_milo(tmp_path):
    store = make_store(tmp_path)
    store.seed_inventory()
    stock = store.stock_by_rack()
    assert stock[("MILO-24", config.RACK_A)] == 1  # below the reserve floor of 3
    assert stock[("MILO-24", config.RACK_B)] == 4
    assert config.reserve_floor_of("MILO-24") == 3
    # the other SKUs sit at/above their floors on the pick face
    for sku in ("NESCAFE-12", "MAGGI-30", "DUTCHLADY-6"):
        assert stock[(sku, config.RACK_A)] >= config.reserve_floor_of(sku)
    # at most two cartons per shelf level
    from collections import Counter
    per_level = Counter((c.location, c.level) for c in store.cartons.values())
    assert max(per_level.values()) <= 2
    # every seeded carton has a level on its rack
    for c in store.cartons.values():
        assert c.level is not None
    # seeding is a no-op when cartons already exist
    store.seed_inventory()
    assert len(store.cartons) == 15


def test_startup_seeds_the_inventory(tmp_path):
    store = Store(str(tmp_path / "s.db"))
    app = create_app(store=store, run_tick_loop=False)
    client = TestClient(app)
    with client:
        state = client.get("/state").json()
    stock = {}
    for c in state["cartons"]:
        stock[(c["sku"], c["location"])] = stock.get((c["sku"], c["location"]), 0) + 1
    assert stock[("MILO-24", config.RACK_A)] == 1
    assert stock[("MILO-24", config.RACK_B)] == 4


# ---- shortage alerts ----


def test_shortage_alert_fires_on_load_and_updates_with_scans(tmp_path):
    client, store = make_client(tmp_path)
    with client:
        tick(store, 1.0)
        shortages = [a for a in store.alerts if a.kind == "shortage"]
        assert len(shortages) == 1
        assert shortages[0].id == "shortage-MILO-24-RACK-A"
        assert "MILO-24" in shortages[0].text and "Rack A" in shortages[0].text
        assert shortages[0].rm_at_risk == pytest.approx(2 * 96.0)
        # scans onto RACK-A cover the shortage (1 seeded + 2 scanned = 3)
        for mid in (122, 123):
            assert client.post("/scan", json={"carton": mid, "to": "RACK-A"}).status_code == 200
        tick(store, 2.0)
        assert not any(a.kind == "shortage" for a in store.alerts)
        # ...and scanning one back off re-raises it
        client.post("/scan", json={"carton": 122, "to": "T1"})
        tick(store, 3.0)
        assert any(a.kind == "shortage" for a in store.alerts)


# ---- replenishment plan ----


def test_replenish_plan_moves_from_the_reserve_rack(tmp_path):
    client, store = make_client(tmp_path)
    with client:
        r = client.post("/replenish/plan")
        assert r.status_code == 200
        body = r.json()
    assert body["source"] == "rules"  # no API key in the test env
    assert body["steps"], body
    first = body["steps"][0]
    assert "Move 2 x MILO-24" in first
    assert "Rack B" in first and "Rack A" in first and "T1" in first
    assert any("Rebalance" in s for s in body["steps"])
    assert body["explain"]


def test_replenish_plan_reorders_without_a_donor(tmp_path, monkeypatch):
    client, store = make_client(tmp_path, seed=False, monkeypatch=monkeypatch)
    with client:
        # a lone MILO carton scanned onto the pick face, nowhere else to
        # take it from
        assert client.post("/scan", json={"carton": 101, "to": "RACK-A"}).status_code == 200
        r = client.post("/replenish/plan")
        body = r.json()
    assert any("Reorder" in s and "MILO-24" in s for s in body["steps"])


def test_replenish_plan_healthy_stock_has_no_steps(tmp_path, monkeypatch):
    client, store = make_client(tmp_path, seed=False, monkeypatch=monkeypatch)
    with client:
        # cover the pick face: 3 x MILO scanned onto RACK-A
        for mid in (101, 102, 103):
            assert client.post("/scan", json={"carton": mid, "to": "RACK-A"}).status_code == 200
        body = client.post("/replenish/plan").json()
    assert body["steps"] == []
    assert body["summary"].startswith("All racks")


# ---- Hunyuan explanation (HTTP mocked) ----


class FakeResp:
    def raise_for_status(self):
        pass

    def json(self):
        return {"choices": [{"message": {"content": "  Hunyuan says move the stock.  "}}]}


def test_replenish_uses_hunyuan_when_key_is_set(monkeypatch):
    monkeypatch.setenv("HUNYUAN_API_KEY", "test-key")
    seen = {}

    def fake_post(url, **kw):
        seen["url"] = url
        seen["kw"] = kw
        return FakeResp()

    monkeypatch.setattr(explain.httpx, "post", fake_post)
    text, source = explain.explain_replenish(
        "1 shortage: MILO-24 at Rack A (1/3)",
        ["Move 2 x MILO-24 from Rack B level 1 to Rack A level 1 using T1"],
        [{"sku": "MILO-24", "rack": "RACK-A", "count": 1, "floor": 3, "need": 2}],
    )
    assert source == "hunyuan"
    assert text == "Hunyuan says move the stock."  # trimmed, untouched content
    assert seen["url"].endswith("/chat/completions")
    assert seen["kw"]["headers"]["Authorization"] == "Bearer test-key"
    assert seen["kw"]["timeout"] == explain.HUNYUAN_TIMEOUT_S == 15.0
    assert seen["kw"]["json"]["model"] == "hunyuan-turbos-latest"


def test_replenish_falls_back_without_a_key(monkeypatch):
    monkeypatch.delenv("HUNYUAN_API_KEY", raising=False)
    called = False

    def fake_post(*a, **kw):
        nonlocal called
        called = True
        return FakeResp()

    monkeypatch.setattr(explain.httpx, "post", fake_post)
    text, source = explain.explain_replenish("1 shortage: MILO-24", ["Move 2 x MILO-24"], [])
    assert source == "rules"
    assert "Move 2 x MILO-24" in text
    assert not called  # no HTTP call without a key


def test_replenish_falls_back_on_http_error(monkeypatch):
    monkeypatch.setenv("HUNYUAN_API_KEY", "test-key")

    def boom(*a, **kw):
        raise RuntimeError("network down")

    monkeypatch.setattr(explain.httpx, "post", boom)
    text, source = explain.explain_replenish("1 shortage: MILO-24", ["Move 2 x MILO-24"], [])
    assert source == "rules"
    assert "Move 2 x MILO-24" in text


def test_whatif_explain_source_follows_the_same_path(tmp_path, monkeypatch):
    client, _store = make_client(tmp_path, seed=False, monkeypatch=monkeypatch)
    monkeypatch.delenv("HUNYUAN_API_KEY", raising=False)
    with client:
        body = client.post("/whatif", json={}).json()
    assert body["source"] == "rules"
    assert body["explain"]

    monkeypatch.setenv("HUNYUAN_API_KEY", "test-key")
    monkeypatch.setattr(explain.httpx, "post", lambda *a, **kw: FakeResp())
    with client:
        body = client.post("/whatif", json={}).json()
    assert body["source"] == "hunyuan"
