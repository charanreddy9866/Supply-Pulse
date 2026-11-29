"""Smart-bin simulator: publishes realistic, noisy load-cell readings.

Each simulated bin holds an item with a known unit weight. Every tick it reports its
weight with sensor noise; now and then people take items, someone leans on the bin
(a spike the pipeline must ignore), and occasionally a donation restocks it.

    # over MQTT (docker compose setup)
    python simulator/simulate.py --mqtt localhost:1883

    # over HTTP (single-process dev mode)
    python simulator/simulate.py --http http://localhost:8000
"""

from __future__ import annotations

import argparse
import json
import random
import time
import urllib.request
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
DEFAULT_BINS = [
    SimBin("bin-blankets-01", 2400.0, 900.0, 40, 60),
    SimBin("bin-canned-01", 1800.0, 400.0, 120, 200),
    SimBin("bin-water-01", 3000.0, 520.0, 150, 240),
]


def step(b: SimBin, rng: random.Random, take_prob: float) -> tuple[float, str | None]:
    """Advance one tick; returns (reported weight, description of what happened)."""
    what = None
    r = rng.random()
    if r < take_prob and b.units > 0:
        n = min(b.units, rng.randint(1, 4))
        b.units -= n
        what = f"took {n}"
    elif r < take_prob + 0.004:
        n = rng.randint(b.capacity // 4, b.capacity // 2)
        b.units = min(b.capacity, b.units + n)
        what = f"donation +{n}"
    w = b.weight(rng)
    if rng.random() < 0.03:
        w += rng.uniform(5000, 15000)
        what = (what + ", " if what else "") + "spike (lean)"
    return round(w, 1), what


def make_sender(args):
    if args.mqtt:
        import paho.mqtt.client as mqtt

        host, _, port = args.mqtt.partition(":")
        client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id="supplypulse-simulator")
        client.connect(host, int(port or 1883))
        client.loop_start()

        def send(bin_id: str, weight: float) -> None:
            client.publish(
                f"supplypulse/bins/{bin_id}/reading",
                json.dumps({"bin_id": bin_id, "weight_g": weight, "ts": time.time()}),
                qos=1,
            )

        return send

    base = args.http.rstrip("/")

    def send(bin_id: str, weight: float) -> None:
        req = urllib.request.Request(
            f"{base}/ingest/reading",
            data=json.dumps({"bin_id": bin_id, "weight_g": weight}).encode(),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        urllib.request.urlopen(req, timeout=5).read()

    return send


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    dest = p.add_mutually_exclusive_group(required=True)
    dest.add_argument("--mqtt", help="host:port of the MQTT broker")
    dest.add_argument("--http", help="base URL of the ingestion API")
    p.add_argument("--interval", type=float, default=1.0, help="seconds between ticks")
    p.add_argument("--take-prob", type=float, default=0.08, help="chance per tick someone takes items")
    p.add_argument("--ticks", type=int, default=0, help="stop after N ticks (0 = forever)")
    p.add_argument("--seed", type=int, default=None)
    args = p.parse_args()

    rng = random.Random(args.seed)
    send = make_sender(args)
    tick = 0
    print(f"simulating {len(DEFAULT_BINS)} bins; Ctrl+C to stop")
    try:
        while not args.ticks or tick < args.ticks:
            for b in DEFAULT_BINS:
                w, what = step(b, rng, args.take_prob)
                send(b.bin_id, w)
                if what:
                    print(f"[{tick:05d}] {b.bin_id}: {what} -> {b.units} units ({w} g)")
            tick += 1
            time.sleep(args.interval)
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
