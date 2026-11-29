"""Read models used by the gateway API, the donor page and AI insights."""

from __future__ import annotations

from datetime import timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .context import AppContext
from .db import Alert, Forecast, Item, StockEvent, utcnow

URGENCY = {"out": 3, "low": 2, "runout_soon": 1, "ok": 0}


def latest_forecasts(s: Session) -> dict[int, Forecast]:
    latest = (
        select(Forecast.item_id, func.max(Forecast.id).label("fid"))
        .group_by(Forecast.item_id)
        .subquery()
    )
    rows = s.scalars(select(Forecast).join(latest, Forecast.id == latest.c.fid))
    return {f.item_id: f for f in rows}


def status_for(
    item: Item, forecast: Forecast | None, runout_hours: float, min_confidence: float = 0.3
) -> str:
    if item.current_qty <= 0:
        return "out"
    if item.current_qty <= item.min_threshold:
        return "low"
    if forecast and forecast.predicted_runout_at and forecast.confidence >= min_confidence:
        if forecast.predicted_runout_at - utcnow() <= timedelta(hours=runout_hours):
            return "runout_soon"
    return "ok"


def item_view(item: Item, forecast: Forecast | None, settings) -> dict:
    return {
        "id": item.id,
        "name": item.name,
        "category": item.category,
        "unit": item.unit,
        "qty": item.current_qty,
        "min_threshold": item.min_threshold,
        "target_qty": item.target_qty,
        "updated_at": item.updated_at.isoformat() if item.updated_at else None,
        "status": status_for(
            item, forecast, settings.alert_runout_hours, settings.min_forecast_confidence
        ),
        "burn_rate_per_day": forecast.burn_rate_per_day if forecast else None,
        "predicted_runout_at": (
            forecast.predicted_runout_at.isoformat()
            if forecast and forecast.predicted_runout_at
            else None
        ),
        "forecast_confidence": forecast.confidence if forecast else None,
    }


def list_items(ctx: AppContext) -> list[dict]:
    with ctx.session() as s:
        forecasts = latest_forecasts(s)
        items = s.scalars(select(Item).order_by(Item.category, Item.name))
        return [item_view(i, forecasts.get(i.id), ctx.settings) for i in items]


def get_item(ctx: AppContext, item_id: int) -> dict | None:
    with ctx.session() as s:
        item = s.get(Item, item_id)
        if item is None:
            return None
        return item_view(item, latest_forecasts(s).get(item_id), ctx.settings)


def needs(ctx: AppContext) -> list[dict]:
    """Items below target, most urgent first: the public 'what we need right now' list."""
    out = []
    for it in list_items(ctx):
        short = it["target_qty"] - it["qty"]
        if short <= 0 and it["status"] == "ok":
            continue
        out.append({**it, "needed": max(short, 0), "urgency": URGENCY[it["status"]]})
    far = "9999"
    out.sort(key=lambda x: (-x["urgency"], x["predicted_runout_at"] or far, -x["needed"]))
    return out


def recent_events(ctx: AppContext, item_id: int, limit: int = 100) -> list[dict]:
    with ctx.session() as s:
        rows = s.scalars(
            select(StockEvent)
            .where(StockEvent.item_id == item_id)
            .order_by(StockEvent.ts.desc())
            .limit(limit)
        )
        return [
            {
                "ts": e.ts.isoformat(),
                "delta": e.delta,
                "qty_after": e.qty_after,
                "source": e.source,
                "note": e.note,
            }
            for e in rows
        ]


def alerts(ctx: AppContext, active_only: bool = True, limit: int = 100) -> list[dict]:
    with ctx.session() as s:
        q = select(Alert, Item.name).join(Item, Item.id == Alert.item_id)
        if active_only:
            q = q.where(Alert.resolved_at.is_(None))
        rows = s.execute(q.order_by(Alert.created_at.desc()).limit(limit)).all()
        return [
            {
                "id": a.id,
                "item_id": a.item_id,
                "item_name": name,
                "type": a.type,
                "message": a.message,
                "created_at": a.created_at.isoformat(),
                "resolved_at": a.resolved_at.isoformat() if a.resolved_at else None,
            }
            for a, name in rows
        ]


def usage_summary(ctx: AppContext, days: int = 7) -> list[dict]:
    """Per-item consumption, restocks and alert counts over the period."""
    since = utcnow() - timedelta(days=days)
    with ctx.session() as s:
        used = dict(
            s.execute(
                select(StockEvent.item_id, func.sum(-StockEvent.delta))
                .where(StockEvent.ts >= since, StockEvent.delta < 0)
                .group_by(StockEvent.item_id)
            ).all()
        )
        restocked = dict(
            s.execute(
                select(StockEvent.item_id, func.sum(StockEvent.delta))
                .where(StockEvent.ts >= since, StockEvent.delta > 0)
                .group_by(StockEvent.item_id)
            ).all()
        )
        outs = dict(
            s.execute(
                select(Alert.item_id, func.count())
                .where(Alert.created_at >= since, Alert.type == "OUT_OF_STOCK")
                .group_by(Alert.item_id)
            ).all()
        )
    rows = []
    for it in list_items(ctx):
        rows.append(
            {
                "name": it["name"],
                "category": it["category"],
                "qty": it["qty"],
                "target_qty": it["target_qty"],
                "status": it["status"],
                "used": int(used.get(it["id"], 0) or 0),
                "restocked": int(restocked.get(it["id"], 0) or 0),
                "stockouts": int(outs.get(it["id"], 0) or 0),
                "burn_rate_per_day": it["burn_rate_per_day"],
                "predicted_runout_at": it["predicted_runout_at"],
            }
        )
    return rows
