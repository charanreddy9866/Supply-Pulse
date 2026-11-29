"""Demo mode (SP_DEMO_MODE=true): makes a hosted instance look alive with no hardware.

On startup it seeds demo data if the database is empty, then a background thread
* feeds simulated smart-bin readings through the real SensorPipeline, and
* makes occasional manual check-outs / donation check-ins for items without a bin,
so every visitor sees stock moving, forecasts updating and alerts opening and clearing.
"""

from __future__ import annotations

import logging
import random
import threading

from sqlalchemy import select

from .context import AppContext
from .db import Bin, Item
from .events import STOCK_ADJUSTED, Event
from .ingestion.sensor import SensorPipeline
from .seed import seed
from .simulation import default_bins, step

log = logging.getLogger(__name__)


class DemoRunner:
    def __init__(self, ctx: AppContext, pipeline: SensorPipeline, interval_s: float = 2.0,
                 rng: random.Random | None = None) -> None:
        self.ctx = ctx
        self.pipeline = pipeline
        self.interval_s = interval_s
        self.rng = rng or random.Random()
        self.stop_event = threading.Event()
        self._thread: threading.Thread | None = None
        self.bins = default_bins()
        self.manual_items: list[tuple[int, int, int]] = []  # (item_id, min_threshold, target)

    def prepare(self) -> None:
        seed(self.ctx, history_days=14)
        with self.ctx.session() as s:
            qty_by_bin = {b.id: b.item.current_qty for b in s.scalars(select(Bin))}
            bin_items = {b.item_id for b in s.scalars(select(Bin))}
            self.manual_items = [
                (i.id, i.min_threshold, i.target_qty)
                for i in s.scalars(select(Item))
                if i.id not in bin_items
            ]
        # Start each simulated bin at the seeded count so the first readings don't jump.
        for b in self.bins:
            if b.bin_id in qty_by_bin:
                b.units = min(qty_by_bin[b.bin_id], b.capacity)

    def tick(self) -> None:
        for b in self.bins:
            weight, _ = step(b, self.rng, take_prob=0.03, low_restock_prob=0.05)
            try:
                self.pipeline.ingest(b.bin_id, weight)
            except KeyError:
                pass
        if self.manual_items and self.rng.random() < 0.15:
            item_id, threshold, target = self.rng.choice(self.manual_items)
            with self.ctx.session() as s:
                qty = s.get(Item, item_id).current_qty
            if qty <= threshold and self.rng.random() < 0.3:
                delta, note = self.rng.randint(target // 3, target // 2), "donation received (demo)"
            elif qty > 0:
                delta, note = -self.rng.randint(1, 3), "check-out (demo)"
            else:
                return
            self.ctx.bus.publish(Event(type=STOCK_ADJUSTED, payload={
                "item_id": item_id, "delta": delta, "note": note, "source": "manual"}))

    def _run(self) -> None:
        while not self.stop_event.wait(self.interval_s):
            try:
                self.tick()
            except Exception:
                log.exception("demo tick failed")

    def start(self) -> None:
        self.prepare()
        self._thread = threading.Thread(target=self._run, name="demo", daemon=True)
        self._thread.start()
        log.info("demo mode running: simulated bins every %.1fs", self.interval_s)

    def stop(self) -> None:
        self.stop_event.set()
        if self._thread:
            self._thread.join(timeout=5)
