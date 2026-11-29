import random

from supplypulse import queries
from supplypulse.demo import DemoRunner
from supplypulse.ingestion.sensor import SensorPipeline
from supplypulse.services import AlertService, ForecastingService, InventoryService


def test_demo_seeds_and_moves_stock(ctx):
    for svc in (InventoryService(ctx), ForecastingService(ctx), AlertService(ctx)):
        ctx.bus.subscribe(svc.name, svc.handle)
    runner = DemoRunner(ctx, SensorPipeline(ctx, window=3, stable_readings=2), rng=random.Random(1))
    runner.prepare()
    before = {i["name"]: i["qty"] for i in queries.list_items(ctx)}
    assert len(before) == 8

    # simulated bins start at the seeded counts, so the first readings don't jump
    sim = {b.bin_id: b.units for b in runner.bins}
    assert sim["bin-blankets-01"] == min(before["Blankets"], 60)

    for _ in range(150):
        runner.tick()
    after = {i["name"]: i["qty"] for i in queries.list_items(ctx)}
    assert after != before
    sources = {e["source"] for e in queries.recent_events(ctx, 1, 500)}
    assert "sensor" in sources

    runner.prepare()  # restart: must not re-seed an existing database
    assert len(queries.list_items(ctx)) == 8


def test_health_reports_demo_flag(client):
    assert client.get("/health").json()["demo"] is False
