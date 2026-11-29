"""Load demo items and bins, optionally with 14 days of realistic usage history.

    python -m supplypulse.seed --history
"""

from __future__ import annotations

import argparse
import random
from datetime import timedelta
from uuid import uuid4

from sqlalchemy import select

from .context import AppContext, build_context
from .db import Bin, Item, StockEvent, utcnow
from .services.alerts import AlertService
from .services.forecasting import ForecastingService

# name, category, unit, unit_weight_g, min_threshold, target_qty, avg daily use
DEMO_ITEMS = [
    ("Blankets", "bedding", "blankets", 900.0, 15, 80, 6),
    ("Hygiene kits", "hygiene", "kits", 350.0, 20, 120, 14),
    ("Canned food", "food", "cans", 400.0, 40, 300, 35),
    ("Bottled water", "food", "bottles", 520.0, 48, 400, 60),
    ("Socks", "clothing", "pairs", 60.0, 30, 200, 18),
    ("Diapers", "baby", "packs", 1100.0, 5, 40, 2),
    ("Toothpaste", "hygiene", "tubes", 130.0, 15, 100, 7),
    ("Winter coats", "clothing", "coats", None, 5, 40, 1.5),
]

# bin id, item name, location, tare (empty bin weight, g)
DEMO_BINS = [
    ("bin-blankets-01", "Blankets", "Storage room A", 2400.0),
    ("bin-canned-01", "Canned food", "Pantry shelf 1", 1800.0),
    ("bin-water-01", "Bottled water", "Pantry floor", 3000.0),
]


def seed(ctx: AppContext, history_days: int = 0, rng: random.Random | None = None) -> None:
    rng = rng or random.Random(42)
    now = utcnow()
    with ctx.session() as s:
        if s.scalar(select(Item.id).limit(1)):
            print("database already has items; skipping seed")
            return
        items = {}
        for name, cat, unit, uw, mn, target, _ in DEMO_ITEMS:
            it = Item(name=name, category=cat, unit=unit, unit_weight_g=uw,
                      min_threshold=mn, target_qty=target, current_qty=0)
            s.add(it)
            items[name] = it
        s.flush()
        for bin_id, item_name, loc, tare in DEMO_BINS:
            s.add(Bin(id=bin_id, item_id=items[item_name].id, location=loc, tare_g=tare))

        for name, *_, target, daily in DEMO_ITEMS:
            it = items[name]
            qty = int(target * rng.uniform(0.5, 0.9))
            t = now - timedelta(days=history_days)
            s.add(StockEvent(event_id=uuid4().hex, item_id=it.id, delta=qty, qty_after=qty,
                             source="seed", note="initial stock", ts=t))
            for day in range(history_days):
                day_start = now - timedelta(days=history_days - day)
                weekend = day_start.weekday() >= 5
                used_today = max(0, round(rng.gauss(daily * (1.3 if weekend else 1.0), daily * 0.25)))
                # spread usage over a few distributions per day
                for _ in range(rng.randint(2, 5)):
                    if used_today <= 0 or qty <= 0:
                        break
                    take = min(qty, max(1, round(used_today / rng.randint(1, 3))))
                    used_today -= take
                    qty -= take
                    ts = day_start + timedelta(hours=rng.uniform(7, 21))
                    s.add(StockEvent(event_id=uuid4().hex, item_id=it.id, delta=-take,
                                     qty_after=qty, source="seed", note="distribution", ts=ts))
                if qty < it.min_threshold * 1.5 and rng.random() < 0.6:  # donation arrives
                    gift = round(target * rng.uniform(0.3, 0.6))
                    qty += gift
                    s.add(StockEvent(event_id=uuid4().hex, item_id=it.id, delta=gift, qty_after=qty,
                                     source="seed", note="donation received",
                                     ts=day_start + timedelta(hours=rng.uniform(9, 17))))
            it.current_qty = qty
            it.updated_at = now
        s.commit()
        ids = [it.id for it in items.values()]
    # Evaluate alert rules on the seeded state. The forecaster publishes forecast.updated
    # on ctx.bus; alerts listens there in dev/Redis mode, so call it directly here too.
    alerts = AlertService(ctx)
    forecaster = ForecastingService(ctx)
    with ctx.session() as s:
        for it in s.scalars(select(Item)):
            alerts._on_inventory({"item_id": it.id, "name": it.name, "qty": it.current_qty,
                                  "min_threshold": it.min_threshold})
    for item_id in ids:
        f = forecaster.recompute(item_id)
        alerts._on_forecast({
            "item_id": item_id,
            "burn_rate_per_day": f.burn_rate_per_day,
            "predicted_runout_at": f.predicted_runout_at.isoformat() if f.predicted_runout_at else None,
        })
    print(f"seeded {len(DEMO_ITEMS)} items, {len(DEMO_BINS)} bins, {history_days} days of history")


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--history", action="store_true", help="generate 14 days of usage history")
    p.add_argument("--days", type=int, default=14)
    args = p.parse_args(argv)
    from .bus import InMemoryBus  # seeding never needs the real bus

    seed(build_context(bus=InMemoryBus()), args.days if args.history else 0)


if __name__ == "__main__":
    main()
