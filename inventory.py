"""Inventory service: the source of truth for current stock.

Consumes stock.adjusted / stock.measured, appends to stock_events, updates the item's
count and emits inventory.updated. Idempotent on event_id, so a redelivered message
(MQTT retry, Redis re-delivery) is never counted twice.
"""

from __future__ import annotations

import logging

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from ..context import AppContext
from ..db import Item, StockEvent, utcnow
from ..events import INVENTORY_UPDATED, STOCK_ADJUSTED, STOCK_MEASURED, Event

log = logging.getLogger(__name__)


class InventoryService:
    name = "inventory"

    def __init__(self, ctx: AppContext) -> None:
        self.ctx = ctx

    def handle(self, event: Event) -> None:
        if event.type not in (STOCK_ADJUSTED, STOCK_MEASURED):
            return
        p = event.payload
        with self.ctx.session() as s:
            if s.scalar(select(StockEvent.id).where(StockEvent.event_id == event.event_id)):
                log.info("duplicate event %s ignored", event.event_id)
                return
            item = s.get(Item, int(p["item_id"]))
            if item is None:
                log.warning("unknown item_id %s in %s", p.get("item_id"), event.type)
                return

            if event.type == STOCK_ADJUSTED:
                requested = int(p["delta"])
            else:
                requested = int(p["qty"]) - item.current_qty
            new_qty = max(0, item.current_qty + requested)
            delta = new_qty - item.current_qty
            if delta == 0 and event.type == STOCK_MEASURED:
                return  # a sensor confirming the same count is not a change

            item.current_qty = new_qty
            item.updated_at = utcnow()
            s.add(
                StockEvent(
                    event_id=event.event_id,
                    item_id=item.id,
                    delta=delta,
                    qty_after=new_qty,
                    source=p.get("source", "manual"),
                    note=p.get("note"),
                    ts=event.ts,
                )
            )
            try:
                s.commit()
            except IntegrityError:  # concurrent duplicate delivery
                s.rollback()
                return
            payload = {
                "item_id": item.id,
                "name": item.name,
                "qty": new_qty,
                "delta": delta,
                "min_threshold": item.min_threshold,
                "target_qty": item.target_qty,
                "source": p.get("source", "manual"),
            }
        self.ctx.bus.publish(Event(type=INVENTORY_UPDATED, payload=payload))
