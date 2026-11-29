"""Alert service: rule engine over inventory and forecast events.

Rules
  OUT_OF_STOCK  qty == 0
  LOW_STOCK     0 < qty <= min_threshold
  RUNOUT_SOON   forecast says the item runs out within `alert_runout_hours`

At most one open alert per (item, type). Alerts resolve themselves when the condition
clears (e.g. after a restock), which emits alert.resolved.
"""

from __future__ import annotations

from datetime import datetime, timedelta

from sqlalchemy import select

from ..context import AppContext
from ..db import Alert, Item, utcnow
from ..events import ALERT_CREATED, ALERT_RESOLVED, FORECAST_UPDATED, INVENTORY_UPDATED, Event
from ..notifier import Notifier

OUT_OF_STOCK = "OUT_OF_STOCK"
LOW_STOCK = "LOW_STOCK"
RUNOUT_SOON = "RUNOUT_SOON"


class AlertService:
    name = "alerts"

    def __init__(self, ctx: AppContext, notifier: Notifier | None = None) -> None:
        self.ctx = ctx
        self.notifier = notifier or Notifier(ctx.settings)

    def handle(self, event: Event) -> None:
        if event.type == INVENTORY_UPDATED:
            self._on_inventory(event.payload)
        elif event.type == FORECAST_UPDATED:
            self._on_forecast(event.payload)

    def _on_inventory(self, p: dict) -> None:
        item_id, qty, threshold = int(p["item_id"]), int(p["qty"]), int(p["min_threshold"])
        name = p.get("name", f"item {item_id}")
        out = qty == 0
        low = 0 < qty <= threshold
        self._set(item_id, OUT_OF_STOCK, out, f"{name} is out of stock.")
        self._set(
            item_id,
            LOW_STOCK,
            low,
            f"{name} is low: {qty} left (threshold {threshold}).",
        )

    def _on_forecast(self, p: dict) -> None:
        item_id = int(p["item_id"])
        runout = p.get("predicted_runout_at")
        with self.ctx.session() as s:
            item = s.get(Item, item_id)
            if item is None:
                return
            name, qty = item.name, item.current_qty
        soon = False
        hours = None
        confident = float(p.get("confidence", 1.0)) >= self.ctx.settings.min_forecast_confidence
        if runout and qty > 0 and confident:
            runout_dt = datetime.fromisoformat(runout)
            hours = (runout_dt - utcnow()).total_seconds() / 3600
            soon = hours <= self.ctx.settings.alert_runout_hours
        msg = (
            f"{name} is forecast to run out in about {hours:.0f} hours "
            f"({p['burn_rate_per_day']:.1f}/day, {qty} left)."
            if hours is not None
            else ""
        )
        self._set(item_id, RUNOUT_SOON, soon, msg)

    def _set(self, item_id: int, alert_type: str, active: bool, message: str) -> None:
        with self.ctx.session() as s:
            open_alert = s.scalar(
                select(Alert).where(
                    Alert.item_id == item_id,
                    Alert.type == alert_type,
                    Alert.resolved_at.is_(None),
                )
            )
            if active and open_alert is None:
                alert = Alert(item_id=item_id, type=alert_type, message=message)
                s.add(alert)
                s.commit()
                event = Event(
                    type=ALERT_CREATED,
                    payload={
                        "alert_id": alert.id,
                        "item_id": item_id,
                        "type": alert_type,
                        "message": message,
                    },
                )
            elif not active and open_alert is not None:
                open_alert.resolved_at = utcnow()
                s.commit()
                item = s.get(Item, item_id)
                event = Event(
                    type=ALERT_RESOLVED,
                    payload={
                        "alert_id": open_alert.id,
                        "item_id": item_id,
                        "item_name": item.name if item else None,
                        "type": alert_type,
                    },
                )
            else:
                return
        if event.type == ALERT_CREATED:
            self.notifier.send(alert_type.replace("_", " ").title(), message)
        self.ctx.bus.publish(event)


def active_alerts(ctx: AppContext, since: timedelta | None = None) -> list[Alert]:
    with ctx.session() as s:
        q = select(Alert).where(Alert.resolved_at.is_(None)).order_by(Alert.created_at.desc())
        if since:
            q = q.where(Alert.created_at >= utcnow() - since)
        return list(s.scalars(q))
