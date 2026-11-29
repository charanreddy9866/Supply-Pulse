"""WebSocket fan-out: every connected dashboard / donor page gets every live event."""

from __future__ import annotations

import asyncio
import json
import logging

from fastapi import WebSocket

from ..events import Event

log = logging.getLogger(__name__)

LIVE_TYPES = {"inventory.updated", "forecast.updated", "alert.created", "alert.resolved"}


class Hub:
    def __init__(self) -> None:
        self.clients: set[WebSocket] = set()
        self.loop: asyncio.AbstractEventLoop | None = None

    async def connect(self, ws: WebSocket) -> None:
        await ws.accept()
        self.clients.add(ws)

    def disconnect(self, ws: WebSocket) -> None:
        self.clients.discard(ws)

    async def broadcast(self, message: dict) -> None:
        data = json.dumps(message, default=str)
        dead = []
        for ws in list(self.clients):
            try:
                await ws.send_text(data)
            except Exception:
                dead.append(ws)
        for ws in dead:
            self.disconnect(ws)

    def on_event(self, event: Event) -> None:
        """Bus handler; safe to call from any thread."""
        if event.type not in LIVE_TYPES or self.loop is None:
            return
        msg = {"type": event.type, "ts": event.ts.isoformat(), "payload": event.payload}
        self.loop.call_soon_threadsafe(lambda: self.loop.create_task(self.broadcast(msg)))
