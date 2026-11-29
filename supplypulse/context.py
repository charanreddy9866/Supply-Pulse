from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy.orm import sessionmaker

from .bus import make_bus
from .config import Settings, get_settings
from .db import make_session_factory


@dataclass
class AppContext:
    settings: Settings
    session_factory: sessionmaker
    bus: object  # InMemoryBus | RedisStreamBus

    def session(self):
        return self.session_factory()


def build_context(settings: Settings | None = None, bus=None) -> AppContext:
    settings = settings or get_settings()
    return AppContext(
        settings=settings,
        session_factory=make_session_factory(settings.database_url),
        bus=bus if bus is not None else make_bus(settings.redis_url),
    )
