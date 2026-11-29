from __future__ import annotations

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from ..context import AppContext
from ..db import Item
from ..events import STOCK_ADJUSTED, STOCK_MEASURED, Event
from .sensor import SensorPipeline


class Adjustment(BaseModel):
    item_id: int
    delta: int = Field(..., description="Positive = check-in, negative = check-out")
    note: str | None = None
    event_id: str | None = Field(None, description="Client-generated id for safe retries")


class Count(BaseModel):
    item_id: int
    qty: int = Field(..., ge=0)
    note: str | None = None
    event_id: str | None = None


class Reading(BaseModel):
    bin_id: str
    weight_g: float


def build_ingestion_router(ctx: AppContext, pipeline: SensorPipeline) -> APIRouter:
    r = APIRouter(prefix="/ingest", tags=["ingestion"])

    def _check_item(item_id: int) -> None:
        with ctx.session() as s:
            if s.get(Item, item_id) is None:
                raise HTTPException(404, f"item {item_id} not found")

    def _event(type_: str, payload: dict, event_id: str | None) -> Event:
        return Event(type=type_, payload=payload, **({"event_id": event_id} if event_id else {}))

    @r.post("/adjust", status_code=202)
    def adjust(body: Adjustment):
        """Manual check-in / check-out from the staff app."""
        if body.delta == 0:
            raise HTTPException(422, "delta must not be 0")
        _check_item(body.item_id)
        ev = _event(
            STOCK_ADJUSTED,
            {"item_id": body.item_id, "delta": body.delta, "note": body.note, "source": "manual"},
            body.event_id,
        )
        ctx.bus.publish(ev)
        return {"accepted": True, "event_id": ev.event_id}

    @r.post("/count", status_code=202)
    def count(body: Count):
        """Stocktake: set the absolute count."""
        _check_item(body.item_id)
        ev = _event(
            STOCK_MEASURED,
            {"item_id": body.item_id, "qty": body.qty, "note": body.note, "source": "manual"},
            body.event_id,
        )
        ctx.bus.publish(ev)
        return {"accepted": True, "event_id": ev.event_id}

    @r.post("/reading", status_code=202)
    def reading(body: Reading):
        """HTTP alternative to MQTT for sensors."""
        try:
            ev = pipeline.ingest(body.bin_id, body.weight_g)
        except KeyError as exc:
            raise HTTPException(404, str(exc)) from exc
        return {"accepted": True, "emitted": ev is not None, "event_id": ev.event_id if ev else None}

    return r
