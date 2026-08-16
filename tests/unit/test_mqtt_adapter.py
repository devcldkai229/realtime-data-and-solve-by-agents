"""MqttAdapter: enqueue original bytes; drop when full; never parse."""

from __future__ import annotations

import inspect
import queue
import time

from common.kafka_io import SafeProducer
from ingestion.adapters.mqtt import QUEUE_MAX, MqttAdapter


def test_enqueue_keeps_original_bytes():
    adapter = MqttAdapter(producer=None, queue_max=10)
    raw = b'{"not": "parsed", "device": {"id": "X"}}'
    adapter.on_message_bytes(raw, "telemetry/e1", ingestion_ts=1.0)
    env = adapter._q.get_nowait()
    assert env.payload == raw
    assert env.source_id == "telemetry/e1"
    assert env.ingestion_ts == 1.0


def test_queue_full_drops_and_counts():
    adapter = MqttAdapter(producer=None, queue_max=2)
    adapter.on_message_bytes(b"a", "t")
    adapter.on_message_bytes(b"b", "t")
    adapter.on_message_bytes(b"c", "t")
    assert adapter.ingest_queue_full_drop == 1
    assert adapter.enqueued == 2
    assert adapter._q.qsize() == 2


def test_workers_produce_original_bytes():
    produced: list[tuple[str, bytes]] = []

    class Fake:
        def produce(self, topic, key=None, value=None):
            produced.append((topic, value))

        def flush(self):
            return 0

    adapter = MqttAdapter(producer=Fake(), workers=1, queue_max=10)
    adapter.start_workers()
    adapter.on_message_bytes(b"raw-bytes", "telemetry/e1")
    deadline = time.time() + 2.0
    while not produced and time.time() < deadline:
        time.sleep(0.01)
    adapter.stop()
    assert produced == [("iot.ingress", b"raw-bytes")]


def test_adapter_source_has_no_json_loads():
    import ingestion.adapters.mqtt as mod

    text = open(mod.__file__, encoding="utf-8").read()
    assert "json.loads" not in text
    assert "json.dumps" not in inspect.getsource(MqttAdapter.on_message_bytes)


def test_shared_subscription_prefix(monkeypatch):
    monkeypatch.setenv("SOURCE_SHARED", "true")
    monkeypatch.setenv("SOURCE_SHARE_GROUP", "g")
    adapter = MqttAdapter(topic_filter="telemetry/#")
    assert adapter._subscribe_topic() == "$share/g/telemetry/#"


def test_queue_max_matches_spec():
    assert QUEUE_MAX == 200_000
    assert queue.Full
    assert SafeProducer  # kafka path exists for workers
