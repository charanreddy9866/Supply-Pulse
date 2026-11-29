"""Runs against a real Redis (skipped if none is reachable at SP_TEST_REDIS_URL)."""

import os
import threading
import uuid

import pytest

from supplypulse.bus import RedisStreamBus
from supplypulse.events import Event

URL = os.environ.get("SP_TEST_REDIS_URL", "redis://localhost:6379/15")


@pytest.fixture
def bus():
    redis = pytest.importorskip("redis")
    try:
        redis.Redis.from_url(URL).ping()
    except Exception:
        pytest.skip("redis not available")
    b = RedisStreamBus(URL, stream=f"test:{uuid.uuid4().hex}")
    yield b
    b._redis.delete(b.stream)


def test_every_group_sees_every_event(bus):
    for i in range(3):
        bus.publish(Event(type="t", payload={"i": i}))
    seen = {"a": [], "b": []}
    for group in seen:
        bus.consume(group, "c1", lambda e, g=group: seen[g].append(e.payload["i"]),
                    block_ms=100, max_batches=3)
    assert seen == {"a": [0, 1, 2], "b": [0, 1, 2]}


def test_failed_message_stays_pending_and_is_redelivered(bus):
    bus.publish(Event(type="t", payload={"i": 1}))
    bus.consume("g", "c1", lambda e: 1 / 0, block_ms=100, max_batches=3)
    got = []
    bus.consume("g", "c1", lambda e: got.append(e.payload["i"]), block_ms=100, max_batches=3)
    assert got == [1]
    assert bus._redis.xpending(bus.stream, "g")["pending"] == 0


def test_stop_event(bus):
    stop = threading.Event()
    stop.set()
    bus.consume("g", "c1", lambda e: None, block_ms=100, stop=stop)  # returns immediately
