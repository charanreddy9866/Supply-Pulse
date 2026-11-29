from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query, WebSocket, WebSocketDisconnect
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from .. import queries
from ..context import AppContext
from ..db import Bin, Item
from ..services.insights import InsightsService
from .hub import Hub


class ItemIn(BaseModel):
    name: str
    category: str = "general"
    unit: str = "units"
    unit_weight_g: float | None = Field(None, gt=0)
    min_threshold: int = Field(10, ge=0)
    target_qty: int = Field(50, ge=0)


class BinIn(BaseModel):
    id: str
    item_id: int
    location: str = ""
    tare_g: float = 0.0


def build_gateway_router(ctx: AppContext, hub: Hub, insights: InsightsService) -> APIRouter:
    r = APIRouter()

    @r.get("/api/items", tags=["items"])
    def list_items():
        return queries.list_items(ctx)

    @r.post("/api/items", status_code=201, tags=["items"])
    def create_item(body: ItemIn):
        with ctx.session() as s:
            item = Item(**body.model_dump())
            s.add(item)
            try:
                s.commit()
            except IntegrityError as exc:
                raise HTTPException(409, f"item {body.name!r} already exists") from exc
            item_id = item.id
        return queries.get_item(ctx, item_id)

    @r.get("/api/items/{item_id}", tags=["items"])
    def get_item(item_id: int):
        item = queries.get_item(ctx, item_id)
        if item is None:
            raise HTTPException(404, "item not found")
        return item

    @r.get("/api/items/{item_id}/events", tags=["items"])
    def item_events(item_id: int, limit: int = Query(100, le=1000)):
        return queries.recent_events(ctx, item_id, limit)

    @r.get("/api/bins", tags=["bins"])
    def list_bins():
        with ctx.session() as s:
            return [
                {"id": b.id, "item_id": b.item_id, "location": b.location, "tare_g": b.tare_g}
                for b in s.scalars(select(Bin))
            ]

    @r.post("/api/bins", status_code=201, tags=["bins"])
    def create_bin(body: BinIn):
        with ctx.session() as s:
            if s.get(Item, body.item_id) is None:
                raise HTTPException(404, "item not found")
            s.add(Bin(**body.model_dump()))
            try:
                s.commit()
            except IntegrityError as exc:
                raise HTTPException(409, "bin already exists") from exc
        return body

    @r.get("/api/alerts", tags=["alerts"])
    def list_alerts(active: bool = True):
        return queries.alerts(ctx, active_only=active)

    @r.get("/api/needs", tags=["public"])
    def needs():
        """Public 'what we need right now' list for the donor page."""
        return [
            {k: n[k] for k in ("id", "name", "category", "unit", "needed", "status", "urgency")}
            for n in queries.needs(ctx)
        ]

    @r.get("/api/insights/weekly", tags=["insights"])
    def weekly(days: int = Query(7, ge=1, le=90)):
        return insights.weekly_report(days)

    @r.get("/api/insights/donor-appeal", tags=["insights"])
    def donor_appeal():
        return insights.donor_appeal()

    @r.get("/health", tags=["ops"])
    def health():
        return {"ok": True, "llm": insights.llm_enabled, "demo": ctx.settings.demo_mode}

    @r.websocket("/ws")
    async def ws(websocket: WebSocket):
        await hub.connect(websocket)
        try:
            await websocket.send_json({"type": "snapshot", "payload": queries.list_items(ctx)})
            while True:
                await websocket.receive_text()  # keepalive pings from the client
        except WebSocketDisconnect:
            pass
        finally:
            hub.disconnect(websocket)

    return r
