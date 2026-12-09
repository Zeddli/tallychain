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


def test_seed_inventory_opens_the_pick_face_at_its_floors(tmp_path):
    store = make_store(tmp_path)
    store.seed_inventory()
    stock = store.stock_by_rack()
    assert stock[("MILO-24", config.RACK_A)] == 3  # exactly at the floor of 3
    assert stock[("MILO-24", config.RACK_B)] == 4
    assert config.reserve_floor_of("MILO-24") == 3
    # every seeded SKU sits at/above its floor on the pick face, so no
    # shortage alert fires at startup
    for sku in sorted({c.sku for c in store.cartons.values() if c.location == config.RACK_A}):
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
    assert stock[("MILO-24", config.RACK_A)] == 3
    assert stock[("MILO-24", config.RACK_B)] == 4


# ---- shortage alerts ----


def test_no_shortage_on_load_then_one_after_a_milo_scan_to_t1(tmp_path):
    client, store = make_client(tmp_path)
    with client:
        tick(store, 1.0)
        assert not any(a.kind == "shortage" for a in store.alerts)
        # one MILO scanned off the pick face onto T1 drops Rack A to 2/3
        assert client.post("/scan", json={"carton": 100, "to": "T1"}).status_code == 200
        tick(store, 2.0)
        shortages = [a for a in store.alerts if a.kind == "shortage"]
        assert len(shortages) == 1
        assert shortages[0].id == "shortage-MILO-24-RACK-A"
        assert "MILO-24" in shortages[0].text and "Rack A" in shortages[0].text
        assert shortages[0].rm_at_risk == pytest.approx(1 * 96.0)
        # scanning a second one off updates the alert
        assert client.post("/scan", json={"carton": 101, "to": "T1"}).status_code == 200
        tick(store, 3.0)
        shortages = [a for a in store.alerts if a.kind == "shortage"]
        assert len(shortages) == 1
        assert shortages[0].rm_at_risk == pytest.approx(2 * 96.0)
        # ...and scanning both back onto the pick face clears it again
        for mid in (100, 101):
            client.post("/scan", json={"carton": mid, "to": "RACK-A"})
        tick(store, 4.0)
        assert not any(a.kind == "shortage" for a in store.alerts)


# ---- replenishment plan ----


def test_replenish_plan_moves_milo_from_the_reserve_rack(tmp_path):
    client, store = make_client(tmp_path)
    with client:
        # two MILO scanned off the pick face onto T1: Rack A sits at 1/3
        for mid in (100, 101):
            assert client.post("/scan", json={"carton": mid, "to": "T1"}).status_code == 200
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


# ---- unknown stickers scanned onto a trolley/floor take a carton off a rack ----


def test_scan_unknown_milo_id_to_t1_takes_a_carton_off_the_pick_face(tmp_path):
    client, store = make_client(tmp_path)
    with client:
        # sticker 105 is not seeded, but its id range says MILO-24
        assert client.post("/scan", json={"carton": 105, "to": "T1"}).status_code == 200
    stock = store.stock_by_rack()
    # one carton was physically taken off the pick face
    assert stock[("MILO-24", config.RACK_A)] == 2
    assert stock[("MILO-24", config.RACK_B)] == 4  # reserve untouched
    # the scanned sticker is that carton now; the total count is unchanged
    assert len(store.cartons) == 15
    assert store.cartons[105].sku == "MILO-24"
    assert store.cartons[105].location == "T1"


def test_scan_unknown_id_onto_a_rack_removes_nothing(tmp_path):
    client, store = make_client(tmp_path)
    with client:
        assert client.post("/scan", json={"carton": 106, "to": "RACK-B"}).status_code == 200
    stock = store.stock_by_rack()
    # a scan onto a rack just adds the new carton there
    assert stock[("MILO-24", config.RACK_A)] == 3
    assert stock[("MILO-24", config.RACK_B)] == 5
    assert len(store.cartons) == 16
    assert store.cartons[106].sku == "MILO-24"
    assert store.cartons[106].location == "RACK-B"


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
    assert seen["kw"]["timeout"] == explain.HUNYUAN_TIMEOUT_S == 25.0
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


def test_openrouter_hy3_is_used_when_its_key_is_set(monkeypatch):
    """OPENROUTER_API_KEY switches the explanation to Tencent Hunyuan via OpenRouter."""
    from backend.app import explain

    seen = {}

    class R:
        def raise_for_status(self):
            pass

        def json(self):
            return {"choices": [{"message": {"content": "Hy3 says move 1 MILO."}}]}

    def fake_post(url, headers, json, timeout):
        seen["url"], seen["model"] = url, json["model"]
        return R()

    monkeypatch.delenv("HUNYUAN_API_KEY", raising=False)
    monkeypatch.setenv("OPENROUTER_API_KEY", "test-key")
    monkeypatch.setattr(explain.httpx, "post", fake_post)
    text, source = explain.explain_replenish(
        "1 shortage", ["Move 1 x MILO-24"], [{"sku": "MILO-24", "rack": "RACK-A", "count": 2, "floor": 3}]
    )
    assert (text, source) == ("Hy3 says move 1 MILO.", "hunyuan")
    assert seen["url"] == "https://openrouter.ai/api/v1/chat/completions"
    assert seen["model"] == "tencent/hy4-flash"


def test_no_key_keeps_current_behaviour(monkeypatch):
    from backend.app import explain

    monkeypatch.delenv("HUNYUAN_API_KEY", raising=False)
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    assert explain._hunyuan_settings()["api_key"] == ""
