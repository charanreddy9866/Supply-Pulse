"""Subscribes to sensor readings on MQTT and feeds the SensorPipeline.

Topic:   supplypulse/bins/<bin_id>/reading
Payload: {"weight_g": 4321.5}   (bin_id may also be in the payload)
"""

from __future__ import annotations

import json
import logging

from .sensor import SensorPipeline

log = logging.getLogger(__name__)


def bin_id_from_topic(topic: str) -> str | None:
    parts = topic.split("/")
    return parts[-2] if len(parts) >= 3 and parts[-1] == "reading" else None


def handle_message(pipeline: SensorPipeline, topic: str, raw: bytes) -> None:
    try:
        data = json.loads(raw)
        bin_id = data.get("bin_id") or bin_id_from_topic(topic)
        pipeline.ingest(bin_id, float(data["weight_g"]))
    except KeyError as exc:
        log.warning("dropping reading on %s: %s", topic, exc)
    except (ValueError, TypeError) as exc:
        log.warning("bad payload on %s: %s", topic, exc)


def start_mqtt(pipeline: SensorPipeline, host: str, port: int, topic: str):
    """Start a background MQTT client thread; returns the client."""
    import paho.mqtt.client as mqtt

    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id="supplypulse-ingestion")

    def on_connect(c, userdata, flags, reason_code, properties):
        log.info("MQTT connected (%s); subscribing to %s", reason_code, topic)
        c.subscribe(topic, qos=1)

    client.on_connect = on_connect
    client.on_message = lambda c, u, msg: handle_message(pipeline, msg.topic, msg.payload)
    client.reconnect_delay_set(min_delay=1, max_delay=30)
    client.connect_async(host, port, keepalive=30)
    client.loop_start()
    return client
