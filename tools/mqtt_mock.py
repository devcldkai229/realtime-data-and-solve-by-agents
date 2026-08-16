#!/usr/bin/env python3
"""Publish synthetic MQTT telemetry into EMQX (or any broker) for local tests."""

from __future__ import annotations

import argparse
import json
import random
import time

import paho.mqtt.client as mqtt


def payload_v1(entity_id: str, ts: float, temp: float, hum: float, seq: int) -> dict:
    return {
        "device": {"id": entity_id},
        "ts": ts,
        "seq": seq,
        "data": {"temperature": temp, "humidity": hum, "pressure_hpa": 1010.3},
    }


def payload_v2(entity_id: str, ts: float, temp: float, hum: float, seq: int) -> dict:
    from datetime import datetime, timezone

    iso = datetime.fromtimestamp(ts, tz=timezone.utc).isoformat()
    return {
        "station_id": entity_id,
        "timestamp": iso,
        "seq": seq,
        "temp_c": temp,
        "humidity_pct": hum,
    }


def payload_v3(entity_id: str, ts: float, temp: float, hum: float, seq: int) -> dict:
    return {
        "meta": {"machine_id": entity_id, "site": "hcm"},
        "payload": {
            "time": int(ts * 1000),
            "seq": seq,
            "signals": {"temp_c": temp, "humidity": hum},
        },
    }


VARIANTS = {1: payload_v1, 2: payload_v2, 3: payload_v3}


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--host", default="localhost")
    p.add_argument("--port", type=int, default=1883)
    p.add_argument("--entities", type=int, default=50)
    p.add_argument("--rate", type=float, default=500.0, help="messages per second total")
    p.add_argument("--duration", type=float, default=0.0, help="0 = run until Ctrl+C")
    p.add_argument("--late-ratio", type=float, default=0.0)
    p.add_argument("--dup-ratio", type=float, default=0.0)
    p.add_argument("--schema-variant", type=int, choices=(1, 2, 3), default=1)
    p.add_argument("--topic-prefix", default="telemetry")
    args = p.parse_args()

    build = VARIANTS[args.schema_variant]
    entities = [f"STN_{i:04d}" for i in range(args.entities)]
    seq = {e: 0 for e in entities}

    kwargs = {"client_id": "seal-mqtt-mock", "clean_session": True}
    if hasattr(mqtt, "CallbackAPIVersion"):
        kwargs["callback_api_version"] = mqtt.CallbackAPIVersion.VERSION1
    client = mqtt.Client(**kwargs)
    client.connect(args.host, args.port, keepalive=30)
    client.loop_start()

    interval = 1.0 / args.rate if args.rate > 0 else 0.01
    t0 = time.time()
    n = 0
    try:
        while True:
            if args.duration and (time.time() - t0) >= args.duration:
                break
            entity = random.choice(entities)
            seq[entity] += 1
            now = time.time()
            event_time = now
            if args.late_ratio and random.random() < args.late_ratio:
                event_time = now - random.uniform(180.0, 300.0)
            temp = 28.0 + random.gauss(0, 0.4)
            hum = 75.0 + random.gauss(0, 2.0)
            body = build(entity, event_time, temp, hum, seq[entity])
            raw = json.dumps(body, separators=(",", ":")).encode()
            topic = f"{args.topic_prefix}/{entity}"
            client.publish(topic, raw, qos=1)
            n += 1
            if args.dup_ratio and random.random() < args.dup_ratio:
                client.publish(topic, raw, qos=1)
                n += 1
            time.sleep(interval)
    finally:
        client.loop_stop()
        client.disconnect()
        print(f"published {n} messages in {time.time() - t0:.1f}s")


if __name__ == "__main__":
    main()
