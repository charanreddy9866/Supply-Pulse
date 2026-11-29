import pytest
from fastapi.testclient import TestClient

from supplypulse.apps import create_dev_app
from supplypulse.bus import InMemoryBus
from supplypulse.config import Settings
from supplypulse.context import build_context
from supplypulse.db import Bin, Item


@pytest.fixture
def settings(tmp_path):
    return Settings(
        database_url=f"sqlite:///{tmp_path/'test.db'}",
        redis_url=None,
        smoothing_window=3,
        debounce_readings=2,
        openai_api_key=None,
        _env_file=None,
    )


@pytest.fixture
def ctx(settings):
    return build_context(settings, bus=InMemoryBus())


@pytest.fixture
def blankets(ctx):
    with ctx.session() as s:
        item = Item(name="Blankets", unit="blankets", unit_weight_g=900, min_threshold=5,
                    target_qty=40, current_qty=0)
        s.add(item)
        s.flush()
        s.add(Bin(id="bin-1", item_id=item.id, location="A", tare_g=1000))
        s.commit()
        return item.id


@pytest.fixture
def client(ctx):
    app = create_dev_app(ctx)
    with TestClient(app) as c:
        yield c
