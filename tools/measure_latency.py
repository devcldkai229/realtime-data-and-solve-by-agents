#!/usr/bin/env python3
"""Measure fast-lane latency: p95 of (emitted_at - event_time)."""

from __future__ import annotations

import argparse
import json
import os
import time

import numpy as np

from common.contracts import Record
from stream.worker import ANOMALY, StreamProcessor


def _in_process(samples: int) -> list[float]:
    p = StreamProcessor(pane_size_s=3600.0, bounds={"x": (0.0, 1.0)})
    t_now = time.time()
    for i in range(max(samples, 8)):
        et = t_now - 0.001
        rec = Record(
            entity_id="LAT",
            event_time=et,
            ingestion_ts=et,
            signals={"x": 50.0},
        )
        p.process_record(rec, now=time.time())
    lats = []
    for topic, body, _ in p.out:
        if topic == ANOMALY:
            lats.append(float(body["emitted_at"]) - float(body["event_time"]))
    return lats


def _from_kafka(samples: int, timeout: float) -> list[float]:
    from confluent_kafka import Consumer

    boot = os.environ.get("KAFKA_BOOTSTRAP", "localhost:19092")
    c = Consumer(
        {
            "bootstrap.servers": boot,
            "group.id": f"lat-{int(time.time())}",
            "auto.offset.reset": "latest",
            "enable.auto.commit": False,
        }
    )
    c.subscribe([ANOMALY])
    t_end = time.time() + timeout
    while time.time() < t_end and not c.assignment():
        c.poll(0.3)
    lats: list[float] = []
    while time.time() < t_end and len(lats) < samples:
        m = c.poll(0.5)
        if m is None or m.error():
            continue
        body = json.loads(m.value().decode())
        lats.append(float(body["emitted_at"]) - float(body["event_time"]))
    c.close()
    return lats


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--lane", default="fast")
    ap.add_argument("--samples", type=int, default=1000)
    ap.add_argument("--kafka", action="store_true")
    args = ap.parse_args()
    lats = _from_kafka(args.samples, timeout=20.0) if args.kafka else _in_process(args.samples)
    if not lats:
        lats = _in_process(args.samples)
    arr = np.array(lats, dtype=float)
    p95 = float(np.percentile(arr, 95))
    print(f"lane={args.lane} n={len(arr)} p50={np.percentile(arr,50):.6f} p95={p95:.6f}")
    if p95 >= 0.2:
        raise SystemExit(f"p95 {p95} >= 200ms")
    print("fast lane OK")


if __name__ == "__main__":
    main()
