"""Event bus abstraction.

* InMemoryBus     - single-process dev mode and tests; dispatches synchronously, breadth-first.
* RedisStreamBus  - production; one Redis Stream, one consumer group per service so every
                    service sees every event, with at-least-once delivery (ack after handling).
"""

from __future__ import annotations

import logging
import threading
from collections import deque
from typing import Callable

from .events import Event

log = logging.getLogger(__name__)

STREAM = "supplypulse:events"
Handler = Callable[[Event], None]


class InMemoryBus:
    def __init__(self) -> None:
        self._handlers: list[tuple[str, Handler]] = []
        self._queue: deque[Event] = deque()
        self._lock = threading.RLock()
        self._draining = False
        self.published: list[Event] = []  # handy for tests and debugging

    def subscribe(self, name: str, handler: Handler) -> None:
        self._handlers.append((name, handler))

    def publish(self, event: Event) -> None:
        with self._lock:
            self.published.append(event)
            self._queue.append(event)
            if self._draining:  # an event published from inside a handler is queued
                return
            self._draining = True
            try:
                while self._queue:
                    current = self._queue.popleft()
                    for name, handler in list(self._handlers):
                        try:
                            handler(current)
                        except Exception:  # one bad consumer must not break the others
                            log.exception("handler %s failed on %s", name, current.type)
            finally:
                self._draining = False


class RedisStreamBus:
    def __init__(self, url: str, stream: str = STREAM, maxlen: int = 100_000) -> None:
        import redis

        self._redis = redis.Redis.from_url(url, decode_responses=True)
        self.stream = stream
        self.maxlen = maxlen

    def publish(self, event: Event) -> None:
        self._redis.xadd(
            self.stream, {"data": event.model_dump_json()}, maxlen=self.maxlen, approximate=True
        )

    def _ensure_group(self, group: str) -> None:
        import redis

        try:
            self._redis.xgroup_create(self.stream, group, id="0", mkstream=True)
        except redis.ResponseError as exc:
            if "BUSYGROUP" not in str(exc):
                raise

    def consume(
        self,
        group: str,
        consumer: str,
        handler: Handler,
        block_ms: int = 5000,
        stop: threading.Event | None = None,
        max_batches: int | None = None,
    ) -> None:
        """Consume forever (or until `stop` is set). Pending messages from a crashed
        previous run of this consumer are re-processed first."""
        self._ensure_group(group)
        start_id = "0"  # first read our own pending entries, then switch to new ones
        batches = 0
        while not (stop and stop.is_set()):
            resp = self._redis.xreadgroup(
                group, consumer, {self.stream: start_id}, count=50, block=block_ms
            )
            batches += 1
            entries = resp[0][1] if resp else []
            if start_id != ">":
                if not entries:  # pending backlog is drained
                    start_id = ">"
                    continue
                start_id = entries[-1][0]  # page through pending entries once
            for msg_id, fields in entries:
                try:
                    handler(Event.model_validate_json(fields["data"]))
                except Exception:
                    log.exception("handler failed for %s; leaving it pending", msg_id)
                    continue
                self._redis.xack(self.stream, group, msg_id)
            if max_batches is not None and batches >= max_batches:
                return


def make_bus(redis_url: str | None):
    return RedisStreamBus(redis_url) if redis_url else InMemoryBus()
