"""Turns noisy load-cell readings into clean stock.measured events.

weight (g) -> rolling median (kills spikes, e.g. someone leaning on the bin)
           -> units = round((median - tare) / unit_weight)
           -> debounce: a new count must repeat N times before it is emitted
"""

from __future__ import annotations

import statistics
import threading
from collections import deque
from dataclasses import dataclass, field

from ..context import AppContext
from ..db import Bin
from ..events import STOCK_MEASURED, Event


def weight_to_units(weight_g: float, tare_g: float, unit_weight_g: float) -> int:
    if unit_weight_g <= 0:
        raise ValueError("unit_weight_g must be positive")
    return max(0, round((weight_g - tare_g) / unit_weight_g))


@dataclass
class _BinState:
    window: deque
    last_emitted: int | None = None
    candidate: int | None = None
    candidate_count: int = 0


@dataclass
class SensorPipeline:
    ctx: AppContext
    window: int = 5
    stable_readings: int = 3
    _state: dict[str, _BinState] = field(default_factory=dict)
    _bins: dict[str, tuple[int, float, float]] = field(default_factory=dict)
    _lock: threading.Lock = field(default_factory=threading.Lock)

    @classmethod
    def from_context(cls, ctx: AppContext) -> SensorPipeline:
        return cls(ctx, ctx.settings.smoothing_window, ctx.settings.debounce_readings)

    def _bin_config(self, bin_id: str) -> tuple[int, float, float] | None:
        if bin_id not in self._bins:
            with self.ctx.session() as s:
                b = s.get(Bin, bin_id)
                if b is None or not b.item.unit_weight_g:
                    return None
                self._bins[bin_id] = (b.item_id, b.tare_g, b.item.unit_weight_g)
        return self._bins[bin_id]

    def ingest(self, bin_id: str, weight_g: float) -> Event | None:
        """Feed one reading. Returns the published event when the count changed."""
        cfg = self._bin_config(bin_id)
        if cfg is None:
            raise KeyError(f"unknown or unconfigured bin {bin_id!r}")
        item_id, tare_g, unit_w = cfg
        with self._lock:
            st = self._state.setdefault(bin_id, _BinState(deque(maxlen=self.window)))
            st.window.append(float(weight_g))
            if len(st.window) < st.window.maxlen:
                return None
            units = weight_to_units(statistics.median(st.window), tare_g, unit_w)
            if units == st.last_emitted:
                st.candidate, st.candidate_count = None, 0
                return None
            if units == st.candidate:
                st.candidate_count += 1
            else:
                st.candidate, st.candidate_count = units, 1
            if st.candidate_count < self.stable_readings:
                return None
            st.last_emitted, st.candidate, st.candidate_count = units, None, 0
        event = Event(
            type=STOCK_MEASURED,
            payload={"item_id": item_id, "qty": units, "source": "sensor", "bin_id": bin_id},
        )
        self.ctx.bus.publish(event)
        return event
