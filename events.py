"""Event envelope shared by every component on the bus.

Event types
-----------
stock.adjusted     {item_id, delta, source, note}         a relative change (manual check-in/out)
stock.measured     {item_id, qty, source, bin_id?}        an absolute count (sensor or stocktake)
inventory.updated  {item_id, name, qty, delta, min_threshold, target_qty, source}
forecast.updated   {item_id, burn_rate_per_day, predicted_runout_at, confidence}
alert.created      {alert_id, item_id, type, message}
alert.resolved     {alert_id, item_id, type}
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any
from uuid import uuid4

from pydantic import BaseModel, Field

STOCK_ADJUSTED = "stock.adjusted"
STOCK_MEASURED = "stock.measured"
INVENTORY_UPDATED = "inventory.updated"
FORECAST_UPDATED = "forecast.updated"
ALERT_CREATED = "alert.created"
ALERT_RESOLVED = "alert.resolved"


class Event(BaseModel):
    type: str
    payload: dict[str, Any]
    event_id: str = Field(default_factory=lambda: uuid4().hex)
    ts: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
