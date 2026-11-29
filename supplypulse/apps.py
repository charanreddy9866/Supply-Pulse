"""ASGI applications.

    uvicorn supplypulse.apps:dev_app        # everything in one process, in-memory bus
    uvicorn supplypulse.apps:gateway_app    # REST + WebSocket (Redis mode)
    uvicorn supplypulse.apps:ingestion_app  # ingestion REST + MQTT (Redis mode)
"""

from __future__ import annotations

import asyncio
import contextlib
import logging

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from .bus import STREAM, InMemoryBus
from .config import Settings, get_settings
from .context import AppContext, build_context
from .events import Event
from .gateway.api import build_gateway_router
from .gateway.hub import Hub
from .ingestion.api import build_ingestion_router
from .ingestion.mqtt_listener import start_mqtt
from .ingestion.sensor import SensorPipeline
from .services import AlertService, ForecastingService, InventoryService
from .services.insights import InsightsService

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("supplypulse")


def _base_app(title: str, settings: Settings) -> FastAPI:
    app = FastAPI(title=title, version="0.1.0")
    app.add_middleware(
        CORSMiddleware,
        allow_origins=[o.strip() for o in settings.cors_origins.split(",")],
        allow_methods=["*"],
        allow_headers=["*"],
    )
    return app


def _maybe_start_mqtt(ctx: AppContext, pipeline: SensorPipeline):
    s = ctx.settings
    if s.mqtt_enabled:
        return start_mqtt(pipeline, s.mqtt_host, s.mqtt_port, s.mqtt_topic)
    return None


def create_dev_app(ctx: AppContext | None = None, insights_client=None) -> FastAPI:
    """Single process: ingestion + services + gateway wired through an InMemoryBus."""
    ctx = ctx or build_context(bus=InMemoryBus())
    hub = Hub()
    for svc in (InventoryService(ctx), ForecastingService(ctx), AlertService(ctx)):
        ctx.bus.subscribe(svc.name, svc.handle)
    ctx.bus.subscribe("gateway", hub.on_event)
    pipeline = SensorPipeline.from_context(ctx)
    insights = InsightsService(ctx, client=insights_client)

    @contextlib.asynccontextmanager
    async def lifespan(app: FastAPI):
        hub.loop = asyncio.get_running_loop()
        mqtt = _maybe_start_mqtt(ctx, pipeline)
        demo = None
        if ctx.settings.demo_mode:
            from .demo import DemoRunner

            demo = DemoRunner(ctx, pipeline, ctx.settings.demo_interval_s)
            demo.start()
        yield
        if demo:
            demo.stop()
        if mqtt:
            mqtt.loop_stop()

    app = _base_app("SupplyPulse (dev)", ctx.settings)
    app.router.lifespan_context = lifespan
    app.include_router(build_ingestion_router(ctx, pipeline))
    app.include_router(build_gateway_router(ctx, hub, insights))
    app.state.ctx, app.state.hub, app.state.pipeline = ctx, hub, pipeline
    _serve_web(app, ctx.settings.web_dist)
    return app


def _serve_web(app: FastAPI, dist: str) -> None:
    """Serve the built React app (web/dist) if present, so one process runs the whole demo."""
    from pathlib import Path

    from fastapi.responses import FileResponse
    from fastapi.staticfiles import StaticFiles

    root = Path(dist)
    if not (root / "index.html").is_file():
        return
    app.mount("/assets", StaticFiles(directory=root / "assets"), name="assets")

    @app.get("/", include_in_schema=False)
    @app.get("/needs", include_in_schema=False)
    def index():
        return FileResponse(root / "index.html")


async def _tail_stream(redis_url: str, hub: Hub) -> None:
    """Fan-out read of the event stream (no consumer group: every gateway sees everything)."""
    import redis.asyncio as aioredis

    block_ms = 5000
    # socket timeout must outlive the blocking read, or every idle period raises
    r = aioredis.Redis.from_url(redis_url, decode_responses=True, socket_timeout=block_ms / 1000 + 10)
    # Start from the current tail but track a concrete id (not "$"), so a reconnect
    # after an error resumes where we left off instead of skipping events.
    last_id = None
    while last_id is None:
        try:
            tail = await r.xrevrange(STREAM, count=1)
            last_id = tail[0][0] if tail else "0-0"
        except Exception:
            log.exception("redis not reachable yet; retrying")
            await asyncio.sleep(2)
    while True:
        try:
            resp = await r.xread({STREAM: last_id}, block=block_ms, count=100)
            for _, entries in resp or []:
                for msg_id, fields in entries:
                    last_id = msg_id
                    hub.on_event(Event.model_validate_json(fields["data"]))
        except asyncio.CancelledError:
            await r.aclose()
            raise
        except Exception:
            log.exception("stream tail failed; retrying")
            await asyncio.sleep(2)


def create_gateway_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    ctx = build_context(settings)
    hub = Hub()
    insights = InsightsService(ctx)

    @contextlib.asynccontextmanager
    async def lifespan(app: FastAPI):
        hub.loop = asyncio.get_running_loop()
        task = asyncio.create_task(_tail_stream(settings.redis_url, hub)) if settings.redis_url else None
        yield
        if task:
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task

    app = _base_app("SupplyPulse gateway", settings)
    app.router.lifespan_context = lifespan
    app.include_router(build_gateway_router(ctx, hub, insights))
    return app


def create_ingestion_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    ctx = build_context(settings)
    pipeline = SensorPipeline.from_context(ctx)

    @contextlib.asynccontextmanager
    async def lifespan(app: FastAPI):
        mqtt = _maybe_start_mqtt(ctx, pipeline)
        yield
        if mqtt:
            mqtt.loop_stop()

    app = _base_app("SupplyPulse ingestion", settings)
    app.router.lifespan_context = lifespan
    app.include_router(build_ingestion_router(ctx, pipeline))

    @app.get("/health")
    def health():
        return {"ok": True}

    return app


def __getattr__(name: str):
    # Lazy module-level apps so importing this module doesn't open DB connections.
    factories = {
        "dev_app": create_dev_app,
        "gateway_app": create_gateway_app,
        "ingestion_app": create_ingestion_app,
    }
    if name in factories:
        app = factories[name]()
        globals()[name] = app
        return app
    raise AttributeError(name)
