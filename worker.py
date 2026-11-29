"""Run one (or all) consumer services against the Redis event stream.

    python -m supplypulse.worker inventory
    python -m supplypulse.worker forecasting
    python -m supplypulse.worker alerts
    python -m supplypulse.worker all          # threads, handy for small deployments
"""

from __future__ import annotations

import argparse
import logging
import signal
import socket
import threading

from .bus import RedisStreamBus
from .config import get_settings
from .context import build_context
from .services import AlertService, ForecastingService, InventoryService

SERVICES = {
    "inventory": InventoryService,
    "forecasting": ForecastingService,
    "alerts": AlertService,
}


def main(argv: list[str] | None = None) -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("service", choices=[*SERVICES, "all"])
    args = parser.parse_args(argv)

    settings = get_settings()
    if not settings.redis_url:
        raise SystemExit("SP_REDIS_URL is required for workers (dev mode runs services in-process)")
    ctx = build_context(settings)
    bus: RedisStreamBus = ctx.bus
    stop = threading.Event()
    signal.signal(signal.SIGTERM, lambda *_: stop.set())
    signal.signal(signal.SIGINT, lambda *_: stop.set())

    names = list(SERVICES) if args.service == "all" else [args.service]
    threads = []
    for name in names:
        svc = SERVICES[name](ctx)
        consumer = f"{name}-{socket.gethostname()}"
        t = threading.Thread(
            target=bus.consume,
            kwargs={"group": name, "consumer": consumer, "handler": svc.handle, "block_ms": 2000, "stop": stop},
            name=name,
            daemon=True,
        )
        t.start()
        threads.append(t)
        logging.info("worker %s consuming as %s", name, consumer)
    for t in threads:
        t.join()


if __name__ == "__main__":
    main()
