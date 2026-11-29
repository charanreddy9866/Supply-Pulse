"""End-to-end through the dev app: HTTP in -> bus -> services -> DB -> REST/WebSocket out."""

from types import SimpleNamespace

from supplypulse.events import STOCK_ADJUSTED, Event
from supplypulse.services.insights import InsightsService


def test_checkin_checkout_updates_stock_and_forecast(client, blankets):
    assert client.post("/ingest/adjust", json={"item_id": blankets, "delta": 30}).status_code == 202
    assert client.post("/ingest/adjust", json={"item_id": blankets, "delta": -4}).status_code == 202
    item = client.get(f"/api/items/{blankets}").json()
    assert item["qty"] == 26
    assert item["status"] == "ok"
    assert item["burn_rate_per_day"] > 0
    assert item["predicted_runout_at"] is not None
    events = client.get(f"/api/items/{blankets}/events").json()
    assert [e["delta"] for e in events] == [-4, 30]


def test_stock_never_goes_negative(client, blankets):
    client.post("/ingest/adjust", json={"item_id": blankets, "delta": 3})
    client.post("/ingest/adjust", json={"item_id": blankets, "delta": -10})
    assert client.get(f"/api/items/{blankets}").json()["qty"] == 0


def test_duplicate_event_is_counted_once(client, blankets):
    body = {"item_id": blankets, "delta": 5, "event_id": "retry-me"}
    client.post("/ingest/adjust", json=body)
    client.post("/ingest/adjust", json=body)  # client retry
    assert client.get(f"/api/items/{blankets}").json()["qty"] == 5


def test_low_and_out_alerts_open_and_resolve(client, ctx, blankets):
    client.post("/ingest/adjust", json={"item_id": blankets, "delta": 20})
    client.post("/ingest/adjust", json={"item_id": blankets, "delta": -16})  # 4 left, threshold 5
    types = {a["type"] for a in client.get("/api/alerts").json()}
    assert "LOW_STOCK" in types
    client.post("/ingest/adjust", json={"item_id": blankets, "delta": -4})
    types = {a["type"] for a in client.get("/api/alerts").json()}
    assert "OUT_OF_STOCK" in types and "LOW_STOCK" not in types
    client.post("/ingest/adjust", json={"item_id": blankets, "delta": 40})  # donation
    assert client.get("/api/alerts").json() == []
    resolved = client.get("/api/alerts?active=false").json()
    assert {a["type"] for a in resolved} >= {"LOW_STOCK", "OUT_OF_STOCK"}
    # alert is opened only once while the condition holds
    assert sum(a["type"] == "LOW_STOCK" for a in resolved) == 1


def test_sensor_readings_flow_into_inventory(client, blankets):
    w = lambda n: 1000 + 900 * n  # noqa: E731
    for _ in range(5):
        client.post("/ingest/reading", json={"bin_id": "bin-1", "weight_g": w(12)})
    assert client.get(f"/api/items/{blankets}").json()["qty"] == 12
    for _ in range(5):
        r = client.post("/ingest/reading", json={"bin_id": "bin-1", "weight_g": w(9) + 120})
    item = client.get(f"/api/items/{blankets}").json()
    assert item["qty"] == 9
    assert client.get(f"/api/items/{blankets}/events").json()[0]["source"] == "sensor"
    assert client.post("/ingest/reading", json={"bin_id": "x", "weight_g": 1}).status_code == 404


def test_stocktake_count(client, blankets):
    client.post("/ingest/count", json={"item_id": blankets, "qty": 17})
    assert client.get(f"/api/items/{blankets}").json()["qty"] == 17


def test_validation(client, blankets):
    assert client.post("/ingest/adjust", json={"item_id": 999, "delta": 1}).status_code == 404
    assert client.post("/ingest/adjust", json={"item_id": blankets, "delta": 0}).status_code == 422


def test_websocket_gets_snapshot_and_live_updates(client, blankets):
    with client.websocket_connect("/ws") as ws:
        snap = ws.receive_json()
        assert snap["type"] == "snapshot"
        assert snap["payload"][0]["name"] == "Blankets"
        client.post("/ingest/adjust", json={"item_id": blankets, "delta": 8})
        seen = [ws.receive_json()["type"] for _ in range(2)]
        assert seen[0] == "inventory.updated"
        assert "forecast.updated" in seen


def test_needs_and_insights_template(client, blankets):
    client.post("/ingest/adjust", json={"item_id": blankets, "delta": 3})
    needs = client.get("/api/needs").json()
    assert needs[0]["name"] == "Blankets" and needs[0]["needed"] == 37
    report = client.get("/api/insights/weekly").json()
    assert report["generated_by"] == "template"
    assert "Blankets" in report["text"]
    appeal = client.get("/api/insights/donor-appeal").json()
    assert "blankets" in appeal["text"]


def test_insights_uses_llm_when_available(ctx, blankets):
    calls = []

    class FakeCompletions:
        def create(self, **kw):
            calls.append(kw)
            msg = SimpleNamespace(content="  Blankets are running low.  ")
            return SimpleNamespace(choices=[SimpleNamespace(message=msg)])

    fake = SimpleNamespace(chat=SimpleNamespace(completions=FakeCompletions()))
    out = InsightsService(ctx, client=fake).weekly_report()
    assert out == {**out, "generated_by": "llm", "text": "Blankets are running low."}
    assert "Blankets" in calls[0]["messages"][1]["content"]  # facts are passed in


def test_handler_failure_does_not_break_other_consumers(ctx, blankets):
    from supplypulse.services import InventoryService

    ctx.bus.subscribe("broken", lambda e: 1 / 0)
    ctx.bus.subscribe("inventory", InventoryService(ctx).handle)
    ctx.bus.publish(Event(type=STOCK_ADJUSTED, payload={"item_id": blankets, "delta": 2}))
    with ctx.session() as s:
        from supplypulse.db import Item

        assert s.get(Item, blankets).current_qty == 2
