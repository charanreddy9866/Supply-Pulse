"""Forecasting service: predicts when each item will run out.

Model `burn-ewma-v1`: consumption (negative deltas only, restocks are ignored) is
bucketed by day over a trailing window, then an exponentially weighted average of the
daily totals gives the burn rate, so recent days count more than older ones. Runout =
current qty / burn rate. Confidence grows with the amount of history observed.
"""

from __future__ import annotations

import math
from datetime import datetime, timedelta

from sqlalchemy import select

from ..context import AppContext
from ..db import Forecast, Item, StockEvent, utcnow
from ..events import FORECAST_UPDATED, INVENTORY_UPDATED, Event

MODEL_VERSION = "burn-ewma-v1"


def burn_rate(
    events: list[tuple[datetime, int]],
    now: datetime,
    window_days: int = 14,
    half_life_days: float = 3.0,
) -> tuple[float, float]:
    """Return (units consumed per day, confidence 0..1) from (ts, delta) pairs."""
    start = now - timedelta(days=window_days)
    usage = [(ts, -d) for ts, d in events if d < 0 and start <= ts <= now]
    if not usage:
        return 0.0, 0.0

    first = min(ts for ts, _ in usage)
    span_days = (now - first).total_seconds() / 86400
    if span_days < 1:
        # Under a day of history: extrapolating minutes of activity to a daily rate is
        # wildly unstable, so treat it as "this much was used today" and flag low confidence.
        rate = float(sum(u for _, u in usage))
        return rate, round(min(0.2, len(usage) / 50), 2)

    n_days = min(window_days, math.ceil(span_days))
    daily = [0.0] * n_days  # index 0 = most recent 24h
    for ts, used in usage:
        idx = int((now - ts).total_seconds() // 86400)
        if idx < n_days:
            daily[idx] += used
    decay = 0.5 ** (1 / half_life_days)
    weights = [decay**i for i in range(n_days)]
    rate = sum(w * d for w, d in zip(weights, daily)) / sum(weights)
    confidence = min(1.0, span_days / 7) * min(1.0, len(usage) / 10)
    return rate, round(confidence, 2)


def predict_runout(qty: int, rate_per_day: float, now: datetime) -> datetime | None:
    if qty <= 0:
        return now
    if rate_per_day <= 0:
        return None
    return now + timedelta(days=qty / rate_per_day)


class ForecastingService:
    name = "forecasting"

    def __init__(self, ctx: AppContext) -> None:
        self.ctx = ctx

    def handle(self, event: Event) -> None:
        if event.type != INVENTORY_UPDATED:
            return
        self.recompute(int(event.payload["item_id"]))

    def recompute(self, item_id: int, now: datetime | None = None) -> Forecast | None:
        now = now or utcnow()
        window = self.ctx.settings.forecast_window_days
        with self.ctx.session() as s:
            item = s.get(Item, item_id)
            if item is None:
                return None
            rows = s.execute(
                select(StockEvent.ts, StockEvent.delta).where(
                    StockEvent.item_id == item_id,
                    StockEvent.ts >= now - timedelta(days=window),
                )
            ).all()
            rate, confidence = burn_rate([(r.ts, r.delta) for r in rows], now, window)
            forecast = Forecast(
                item_id=item_id,
                burn_rate_per_day=round(rate, 3),
                predicted_runout_at=predict_runout(item.current_qty, rate, now),
                confidence=confidence,
                model_version=MODEL_VERSION,
                created_at=now,
            )
            s.add(forecast)
            s.commit()
        self.ctx.bus.publish(
            Event(
                type=FORECAST_UPDATED,
                payload={
                    "item_id": item_id,
                    "burn_rate_per_day": forecast.burn_rate_per_day,
                    "predicted_runout_at": (
                        forecast.predicted_runout_at.isoformat()
                        if forecast.predicted_runout_at
                        else None
                    ),
                    "confidence": forecast.confidence,
                },
            )
        )
        return forecast
