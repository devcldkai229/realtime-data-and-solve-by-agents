"""iot.ingress → mapping → DQ gate → iot.raw / iot.dlq."""

from __future__ import annotations

import json
import logging
import os
import time
from typing import Any

from common.devices import DeviceRegistry
from common.freshness import IntervalTracker
from common.kafka_io import BatchConsumer, SafeProducer, make_consumer
from confluent_kafka import OFFSET_END
from derive.engine import DeriveEngine
from ingestion.derived import DerivedRegistry
from ingestion.mapping import MappingLoader, expand_payloads
from ingestion.quality_gate import QualityGate, sanitize_event_time
from store.hot_store import HotStore

log = logging.getLogger(__name__)
INGRESS = "iot.ingress"
RAW = "iot.raw"
DLQ = "iot.dlq"


def _topic_from_msg(msg: Any) -> str:
    key = msg.key()
    if key:
        return key.decode() if isinstance(key, (bytes, bytearray)) else str(key)
    return ""


def process_message(
    raw: bytes,
    *,
    ingestion_ts: float,
    src_topic: str,
    engine,
    gate: QualityGate,
    derived: DerivedRegistry | None = None,
    tracker: IntervalTracker | None = None,
    devices: DeviceRegistry | None = None,
    hot_store: HotStore | None = None,
    derive_engine: DeriveEngine | None = None,
) -> tuple[str, bytes, str | None]:
    """Return (topic, value, key)."""
    try:
        payload = json.loads(raw)
        if not isinstance(payload, dict):
            raise ValueError("not an object")
    except (ValueError, TypeError) as e:
        body = json.dumps({"reason": f"parse:{e}", "raw": raw.decode("utf-8", "replace")}).encode()
        return DLQ, body, None

    results = [
        _process_one(
            row,
            original=payload,
            ingestion_ts=ingestion_ts,
            src_topic=src_topic,
            engine=engine,
            gate=gate,
            derived=derived,
            tracker=tracker,
            devices=devices,
            hot_store=hot_store,
            derive_engine=derive_engine,
        )
        for row in expand_payloads(payload)
    ]
    if not results:
        return "", b"", None
    if len(results) == 1:
        return results[0]
    for topic, value, key in results:
        if topic == RAW:
            return topic, value, key
    return results[-1]


def process_all(
    raw: bytes,
    **kwargs: Any,
) -> list[tuple[str, bytes, str | None]]:
    try:
        payload = json.loads(raw)
        if not isinstance(payload, dict):
            raise ValueError("not an object")
    except (ValueError, TypeError) as e:
        body = json.dumps({"reason": f"parse:{e}", "raw": raw.decode("utf-8", "replace")}).encode()
        return [(DLQ, body, None)]
    return [
        _process_one(row, original=payload, **kwargs)
        for row in expand_payloads(payload)
    ]


def _process_one(
    row: dict[str, Any],
    *,
    original: dict[str, Any],
    ingestion_ts: float,
    src_topic: str,
    engine,
    gate: QualityGate,
    derived: DerivedRegistry | None = None,
    tracker: IntervalTracker | None = None,
    devices: DeviceRegistry | None = None,
    hot_store: HotStore | None = None,
    derive_engine: DeriveEngine | None = None,
) -> tuple[str, bytes, str | None]:
    rec = engine.apply(row, ingestion_ts=ingestion_ts, source_meta={"src_topic": src_topic})
    rec.event_time, et_flags = sanitize_event_time(rec.event_time, rec.ingestion_ts)
    rec.quality.flags = list(dict.fromkeys(list(rec.quality.flags) + et_flags))
    if devices is not None and rec.entity_id:
        spec = devices.get(rec.entity_id)
        if spec is not None and not rec.entity_type:
            rec.entity_type = spec.type
    if derived is not None:
        rec = derived.apply(rec)
    if tracker is not None and rec.entity_id:
        tracker.observe(rec.entity_id, rec.event_time)
        rec.meta["freshness"] = tracker.freshness(rec.entity_id, rec.ingestion_ts).to_dict()
    msg_id = None
    if rec.seq is not None and rec.entity_id:
        msg_id = f"{rec.entity_id}:{rec.seq}"
    rec, action, reason = gate.check(rec, msg_id=msg_id)
    if action == "drop":
        return "", b"", None
    if action == "dlq":
        body = json.dumps({"reason": reason, "raw": original, "entity_id": rec.entity_id}).encode()
        return DLQ, body, rec.entity_id or None
    if hot_store is not None and rec.entity_id:
        if hot_store.is_killed(rec.entity_id):
            return "", b"", None
        _persist_hot(hot_store, rec, derive_engine)
    return RAW, json.dumps(rec.to_dict()).encode(), rec.entity_id


def _persist_hot(hot_store: HotStore, rec: Any, derive_engine: DeriveEngine | None) -> None:
    metrics = {k: float(v) for k, v in rec.signals.items()}
    meta = rec.meta if isinstance(rec.meta, dict) else {}
    freshness = dict(meta.get("freshness") or {})
    flags = list(getattr(getattr(rec, "quality", None), "flags", None) or [])
    freshness["flags"] = flags
    freshness["quality_ratio"] = round(max(0.0, 1.0 - 0.12 * len(flags)), 2)
    freshness["ingest_ts"] = float(getattr(rec, "ingestion_ts", 0.0) or 0.0)
    src_topic = meta.get("src_topic") or ""
    hot_store.set_state(rec.entity_id, metrics, rec.event_time, freshness, src_topic=src_topic)
    for name, val in metrics.items():
        hot_store.append_series(rec.entity_id, name, rec.event_time, val)
    if derive_engine is not None:
        derive_engine.compute_all(hot_store, now=rec.event_time)


def run_forever(
    mapping_path: str = "domain_pack/mapping.yaml",
    group_id: str = "normalizer",
) -> None:
    loader = MappingLoader(mapping_path)
    spec = loader.engine.spec
    pack_dir = os.path.dirname(mapping_path) or "domain_pack"
    devices = DeviceRegistry.from_path(os.environ.get("DEVICES_PATH", os.path.join(pack_dir, "devices.yaml")))
    raw_bounds = spec.get("bounds") or {}
    bounds = {
        str(k): (float(v[0]), float(v[1]))
        for k, v in raw_bounds.items()
        if isinstance(v, (list, tuple)) and len(v) == 2
    }
    bounds.update(devices.quality_bounds())
    gate = QualityGate(bounds=bounds, clock_skew_s=300.0)
    tracker = IntervalTracker(registry=devices)
    derived_path = os.environ.get(
        "DERIVED_PATH",
        os.path.join(pack_dir, "derived.yaml"),
    )
    derived = DerivedRegistry({})
    derive_engine = DeriveEngine.load(derived_path)
    hot_store = HotStore.from_url()
    offset = os.environ.get("KAFKA_OFFSET", "earliest")
    assign = os.environ.get("KAFKA_ASSIGNMENT", "cooperative-sticky")

    def on_assign(consumer, partitions):
        if offset == "latest":
            for p in partitions:
                p.offset = OFFSET_END
        if "cooperative" in assign:
            consumer.incremental_assign(partitions)
        else:
            consumer.assign(partitions)

    consumer = make_consumer(
        group_id,
        [INGRESS],
        on_assign=on_assign,
        **{"auto.offset.reset": offset, "partition.assignment.strategy": assign},
    )
    batch = BatchConsumer(consumer)
    producer = SafeProducer()
    last_map = 0.0

    def handler(msgs):
        nonlocal last_map
        now = time.time()
        if now - last_map >= 2.0:
            loader.reload()
            last_map = now
        for m in msgs:
            ts = time.time()
            for topic, value, key in process_all(
                m.value() or b"",
                ingestion_ts=ts,
                src_topic=_topic_from_msg(m),
                engine=loader.engine,
                gate=gate,
                derived=derived,
                tracker=tracker,
                devices=devices,
                hot_store=hot_store,
                derive_engine=derive_engine,
            ):
                if not topic:
                    continue
                producer.produce(topic, value=value, key=(key.encode() if key else None))

    try:
        while True:
            batch.process_and_commit(handler, producer.flush, n=200, timeout=1.0)
    finally:
        producer.flush()
        consumer.close()


def main() -> None:
    path = os.environ.get("MAPPING_PATH", "domain_pack/mapping.yaml")
    group = os.environ.get("NORMALIZER_GROUP", "normalizer")
    run_forever(mapping_path=path, group_id=group)


if __name__ == "__main__":
    main()
