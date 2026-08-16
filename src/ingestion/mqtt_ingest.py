"""MQTT → mapping → HotStore (and optional Kafka). Used when BTC broker is reachable."""

from __future__ import annotations

import logging
import os

from common.devices import DeviceRegistry
from common.freshness import IntervalTracker
from derive.engine import DeriveEngine
from ingestion.adapters.mqtt import MqttAdapter
from ingestion.derived import DerivedRegistry
from ingestion.mapping import MappingLoader
from ingestion.mqtt_transport import load_dotenv
from ingestion.normalizer import process_all
from ingestion.quality_gate import QualityGate
from store.hot_store import HotStore

log = logging.getLogger("mqtt_ingest")


def run() -> None:
    load_dotenv()
    mapping_path = os.environ.get("MAPPING_PATH", "domain_pack/mapping.yaml")
    pack_dir = os.path.dirname(mapping_path) or "domain_pack"
    loader = MappingLoader(mapping_path)
    spec = loader.engine.spec
    devices = DeviceRegistry.from_path(
        os.environ.get("DEVICES_PATH", os.path.join(pack_dir, "devices.yaml"))
    )
    raw_bounds = spec.get("bounds") or {}
    bounds = {
        str(k): (float(v[0]), float(v[1]))
        for k, v in raw_bounds.items()
        if isinstance(v, (list, tuple)) and len(v) == 2
    }
    bounds.update(devices.quality_bounds())
    gate = QualityGate(bounds=bounds, clock_skew_s=300.0)
    tracker = IntervalTracker(registry=devices)
    derived_path = os.environ.get("DERIVED_PATH", os.path.join(pack_dir, "derived.yaml"))
    derived = DerivedRegistry({})
    derive_engine = DeriveEngine.load(derived_path)
    hot_store = HotStore.from_url()
    backend = type(hot_store.backend).__name__
    log.info("hot store backend=%s", backend)
    if backend == "InMemoryBackend":
        log.warning("Redis not connected — API will not see these metrics unless it shares this process")
    producer = None
    if os.environ.get("INGEST_KAFKA", "0") in ("1", "true", "TRUE", "yes"):
        try:
            from common.kafka_io import SafeProducer

            producer = SafeProducer()
        except Exception as e:
            log.warning("kafka producer skipped: %s", e)

    n_ok = 0

    def handle(env) -> None:
        nonlocal n_ok
        loader.reload()
        rows = process_all(
            env.payload,
            ingestion_ts=env.ingestion_ts,
            src_topic=env.source_id,
            engine=loader.engine,
            gate=gate,
            derived=derived,
            tracker=tracker,
            devices=devices,
            hot_store=hot_store,
            derive_engine=derive_engine,
        )
        keys = [key for topic, _value, key in rows if topic and key]
        n_ok += len(keys)
        log.info("ingest topic=%s entities=%s n=%s", env.source_id, keys, n_ok)
        if producer is None:
            return
        for topic, value, key in rows:
            if not topic:
                continue
            producer.produce(topic, value=value, key=(key.encode() if key else None))

    adapter = MqttAdapter(producer=producer, handler=handle)
    log.info(
        "mqtt ingest %s:%s filter=%s",
        adapter.host,
        adapter.port,
        adapter.topic_filter,
    )
    adapter.connect_and_loop()


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    run()
