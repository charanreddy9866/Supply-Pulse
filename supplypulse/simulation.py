"""Simulated smart bins, shared by the CLI simulator and the in-app demo mode."""

from __future__ import annotations

import random
from dataclasses import dataclass


@dataclass
class SimBin:
    bin_id: str
    tare_g: float
    unit_weight_g: float
    units: int
    capacity: int

    def weight(self, rng: random.Random) -> float:
        return self.tare_g + self.units * self.unit_weight_g + rng.gauss(0, self.unit_weight_g * 0.08)


# Must match the bins created by `python -m supplypulse.seed`.
def default_bins() -> list[SimBin]:
    return [
        SimBin("bin-blankets-01", 2400.0, 900.0, 40, 60),
        SimBin("bin-canned-01", 1800.0, 400.0, 120, 200),
        SimBin("bin-water-01", 3000.0, 520.0, 150, 240),
    ]


def step(
    b: SimBin,
    rng: random.Random,
    take_prob: float,
    donation_prob: float = 0.004,
    low_restock_prob: float = 0.0,
) -> tuple[float, str | None]:
    """Advance one tick; returns (reported weight, description of what happened).

    `low_restock_prob` raises the donation chance once a bin is under 15% full, which
    keeps a long-running demo from sitting empty forever.
    """
    what = None
    r = rng.random()
    p_donate = donation_prob + (low_restock_prob if b.units < b.capacity * 0.15 else 0.0)
    if r < take_prob and b.units > 0:
        n = min(b.units, rng.randint(1, 4))
        b.units -= n
        what = f"took {n}"
    elif r < take_prob + p_donate:
        n = rng.randint(b.capacity // 4, b.capacity // 2)
        b.units = min(b.capacity, b.units + n)
        what = f"donation +{n}"
    w = b.weight(rng)
    if rng.random() < 0.03:
        w += rng.uniform(5000, 15000)
        what = (what + ", " if what else "") + "spike (lean)"
    return round(w, 1), what
