#!/usr/bin/env python3
"""Publish 6 Smart Factory devices. Sink: MQTT broker or in-process HotStore."""

from __future__ import annotations

import argparse
import json
import random
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

DEVICES = {
    "MOTOR_01": {"type": "motor", "current": (12.0, 20.0), "vibration": (0.8, 3.5), "temperature": (45.0, 75.0)},
    "LINE_01": {"type": "electrical_line", "voltage": (375.0, 385.0), "current": (40.0, 65.0)},
    "CONVEYOR_01": {"type": "conveyor", "speed": (0.8, 1.2), "load": (80.0, 250.0)},
    "PRESS_01": {"type": "press", "pressure": (4.0, 8.0)},
    "GAS_01": {"type": "gas_sensor", "gas": (5.0, 50.0)},
    "PROBE_01": {"type": "temperature_probe", "temperature": (600.0, 900.0)},
}


def _mid(lo: float, hi: float) -> float:
    return (lo + hi) / 2.0


def sample(code: str, scenario: str, t0: float, now: float) -> dict[str, float]:
    spec = DEVICES[code]
    elapsed = max(0.0, now - t0)
    out: dict[str, float] = {}
    for k, rng in spec.items():
        if k == "type" or not isinstance(rng, tuple):
            continue
        lo, hi = rng
        out[k] = random.uniform(lo, hi)

    if scenario == "motor_degradation" and code == "MOTOR_01":
        # vibration climbs over ~10 minutes toward 4.8
        frac = min(1.0, elapsed / 600.0)
        out["vibration"] = 1.2 + 3.6 * frac + random.uniform(-0.05, 0.05)
        out["current"] = 16.0 + 6.0 * frac
    elif scenario == "gas_leak" and code == "GAS_01":
        # ~8 ppm/min from 10
        out["gas"] = 10.0 + 8.0 * (elapsed / 60.0) + random.uniform(-0.2, 0.2)
    elif scenario == "line_overload" and code == "LINE_01":
        out["current"] = 90.0 + random.uniform(0, 8)
        out["voltage"] = 370.0 + random.uniform(-2, 2)
    elif scenario == "sensor_stuck" and code == "MOTOR_01":
        out["vibration"] = 2.22
        out["current"] = 15.0
        out["temperature"] = 60.0
    return out


def envelope(code: str, metrics: dict[str, float], ts: float, seq: int) -> dict:
    return {
        "device_code": code,
        "device_type": DEVICES[code]["type"],
        "ts": ts,
        "seq": seq,
        "data": metrics,
    }


def write_hotstore(code: str, metrics: dict[str, float], ts: float) -> None:
    from common.freshness import classify
    from common.devices import DeviceRegistry
    from store.hot_store import get_hot_store

    spec = DeviceRegistry.from_path().get(code)
    interval = spec.expected_interval_s if spec else 1.0
    age = 0.0
    hot = get_hot_store()
    hot.set_state(
        code,
        metrics,
        ts,
        freshness={"age_s": age, "level": classify(age, interval), "expected_interval_s": interval},
    )
    for k, v in metrics.items():
        hot.append_series(code, k, ts, v)
    try:
        from derive.engine import DeriveEngine

        DeriveEngine.load("domain_pack/derived.yaml").compute_all(hot, now=ts)
    except Exception:
        pass


def mark_stale(code: str, age_s: float = 90.0) -> None:
    from store.hot_store import get_hot_store

    hot = get_hot_store()
    st = hot.get_state(code) or {}
    metrics = st.get("metrics") or {"placeholder": 0.0}
    hot.set_state(
        code,
        metrics,
        time.time() - age_s,
        freshness={"age_s": age_s, "level": "STALE" if age_s <= 60 else "STALE", "expected_interval_s": 1.0},
    )
    if age_s > 60:
        hot.set_state(
            code,
            metrics,
            time.time() - age_s,
            freshness={"age_s": age_s, "level": "STALE"},
        )


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--host", default="localhost")
    p.add_argument("--port", type=int, default=1883)
    p.add_argument("--topic-prefix", default="factory")
    p.add_argument("--rate", type=float, default=6.0, help="messages per second total")
    p.add_argument("--duration", type=float, default=0.0)
    p.add_argument("--scenario", default="normal", choices=("normal", "motor_degradation", "gas_leak", "line_overload", "sensor_stuck"))
    p.add_argument("--stale-device", default="")
    p.add_argument("--late-ratio", type=float, default=0.0)
    p.add_argument("--sink", default="mqtt", choices=("mqtt", "hotstore"))
    args = p.parse_args()

    seq = {c: 0 for c in DEVICES}
    t0 = time.time()
    interval = 1.0 / args.rate if args.rate > 0 else 0.2
    codes = list(DEVICES)
    client = None
    if args.sink == "mqtt":
        import paho.mqtt.client as mqtt

        kwargs = {"client_id": "seal-factory-mock", "clean_session": True}
        if hasattr(mqtt, "CallbackAPIVersion"):
            kwargs["callback_api_version"] = mqtt.CallbackAPIVersion.VERSION1
        client = mqtt.Client(**kwargs)
        client.connect(args.host, args.port, keepalive=30)
        client.loop_start()

    n = 0
    try:
        while True:
            now = time.time()
            if args.duration and (now - t0) >= args.duration:
                break
            code = codes[n % len(codes)]
            if args.stale_device and code == args.stale_device:
                n += 1
                time.sleep(interval)
                continue
            seq[code] += 1
            ts = now - (30 if args.late_ratio and random.random() < args.late_ratio else 0)
            metrics = sample(code, args.scenario, t0, now)
            body = envelope(code, metrics, ts, seq[code])
            if args.sink == "hotstore":
                write_hotstore(code, metrics, ts)
            else:
                topic = f"{args.topic_prefix}/{code}"
                client.publish(topic, json.dumps(body), qos=1)
            n += 1
            time.sleep(interval)
    except KeyboardInterrupt:
        pass
    finally:
        if args.stale_device:
            mark_stale(args.stale_device, age_s=90.0)
        if client is not None:
            client.loop_stop()
            client.disconnect()
        print(json.dumps({"published": n, "scenario": args.scenario, "sink": args.sink}))


if __name__ == "__main__":
    main()
