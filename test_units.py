from datetime import datetime, timedelta, timezone

import pytest

from supplypulse.ingestion.mqtt_listener import bin_id_from_topic
from supplypulse.ingestion.sensor import SensorPipeline, weight_to_units
from supplypulse.services.forecasting import burn_rate, predict_runout

NOW = datetime(2026, 11, 28, 12, tzinfo=timezone.utc)


def test_weight_to_units():
    assert weight_to_units(1000 + 900 * 7, 1000, 900) == 7
    assert weight_to_units(1000 + 900 * 7 + 300, 1000, 900) == 7  # rounding noise
    assert weight_to_units(500, 1000, 900) == 0  # never negative
    with pytest.raises(ValueError):
        weight_to_units(1000, 0, 0)


def test_burn_rate_ignores_restocks_and_old_data():
    events = [(NOW - timedelta(days=d, hours=1), -10) for d in range(7)]
    events += [(NOW - timedelta(days=2), +200)]  # restock: not consumption
    events += [(NOW - timedelta(days=40), -999)]  # outside window
    rate, conf = burn_rate(events, NOW, window_days=14)
    assert rate == pytest.approx(10, rel=0.15)
    assert 0.5 < conf <= 1.0


def test_burn_rate_weights_recent_days_more():
    old_heavy = [(NOW - timedelta(days=d, hours=1), -20 if d >= 5 else -5) for d in range(10)]
    recent_heavy = [(NOW - timedelta(days=d, hours=1), -5 if d >= 5 else -20) for d in range(10)]
    assert burn_rate(recent_heavy, NOW)[0] > burn_rate(old_heavy, NOW)[0]


def test_burn_rate_under_a_day_is_low_confidence_not_extrapolated():
    events = [(NOW - timedelta(minutes=5), -16)]
    rate, conf = burn_rate(events, NOW)
    assert rate == 16  # treated as "used today", not 16 per 5 minutes
    assert conf < 0.3


def test_burn_rate_no_usage():
    assert burn_rate([], NOW) == (0.0, 0.0)
    assert burn_rate([(NOW, +5)], NOW) == (0.0, 0.0)


def test_predict_runout():
    assert predict_runout(20, 10, NOW) == NOW + timedelta(days=2)
    assert predict_runout(0, 10, NOW) == NOW
    assert predict_runout(5, 0, NOW) is None


def test_topic_parsing():
    assert bin_id_from_topic("supplypulse/bins/bin-7/reading") == "bin-7"
    assert bin_id_from_topic("other/topic") is None


def test_sensor_pipeline_smooths_spikes_and_debounces(ctx, blankets):
    pipe = SensorPipeline(ctx, window=3, stable_readings=2)
    w = lambda n: 1000 + 900 * n  # noqa: E731
    emitted = [pipe.ingest("bin-1", x) for x in [w(10), w(10), w(10), w(10)]]
    assert [e.payload["qty"] for e in emitted if e] == [10]
    # one spike (someone leans on the bin) must not produce an event
    assert all(pipe.ingest("bin-1", x) is None for x in [w(25), w(10), w(10)])
    # a real removal of 3 blankets is emitted once it is stable
    out = [pipe.ingest("bin-1", w(7)) for _ in range(5)]
    assert [e.payload["qty"] for e in out if e] == [7]


def test_sensor_pipeline_unknown_bin(ctx):
    with pytest.raises(KeyError):
        SensorPipeline(ctx).ingest("nope", 100)
