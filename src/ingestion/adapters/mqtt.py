"""MQTT source adapter: bytes in, iot.ingress out. Never parse payload.

Callback only enqueues. Workers produce Kafka. Queue full → drop + metric.
"""

from __future__ import annotations

import logging
import os
import queue
import threading
import time
from typing import Any

from common.contracts import RawEnvelope

log = logging.getLogger(__name__)

INGRESS_TOPIC = "iot.ingress"
QUEUE_MAX = 200_000
DEFAULT_WORKERS = 4


class MqttAdapter:
    """Subscribe MQTT of BTC (or EMQX local); emit original bytes only."""

    def __init__(
        self,
        host: str | None = None,
        port: int | None = None,
        topic_filter: str | None = None,
        client_id: str | None = None,
        producer: Any | None = None,
        workers: int = DEFAULT_WORKERS,
        queue_max: int = QUEUE_MAX,
        handler: Any | None = None,
    ) -> None:
        from ingestion.mqtt_transport import load_dotenv

        load_dotenv()
        self.host = host or os.environ.get("BTC_MQTT_HOST", "localhost")
        self.port = int(port or os.environ.get("BTC_MQTT_PORT", "1883"))
        self.topic_filter = topic_filter or os.environ.get("BTC_TOPIC_FILTER", "telemetry/#")
        pod = os.environ.get("POD_NAME", "local")
        self.client_id = client_id or f"seal-ingest-{pod}"
        self._producer = producer
        self._handler = handler
        self._q: queue.Queue[RawEnvelope] = queue.Queue(maxsize=queue_max)
        self.ingest_queue_full_drop = 0
        self.enqueued = 0
        self.produced = 0
        self._stop = threading.Event()
        self._workers = workers
        self._threads: list[threading.Thread] = []
        self._client: Any = None

    def _subscribe_topic(self) -> str:
        filt = self.topic_filter
        if os.environ.get("SOURCE_SHARED", "").lower() in ("1", "true", "yes"):
            group = os.environ.get("SOURCE_SHARE_GROUP", "seal-ingest")
            if not filt.startswith("$share/"):
                return f"$share/{group}/{filt}"
        return filt

    def on_message_bytes(self, payload: bytes, topic: str, ingestion_ts: float | None = None) -> None:
        """MQTT callback body: enqueue only. Do not parse payload."""
        env = RawEnvelope(
            payload=payload,
            source_id=topic,
            source_meta={"src_topic": topic},
            ingestion_ts=ingestion_ts if ingestion_ts is not None else time.time(),
        )
        try:
            self._q.put_nowait(env)
            self.enqueued += 1
        except queue.Full:
            self.ingest_queue_full_drop += 1

    def _worker_loop(self) -> None:
        while not self._stop.is_set():
            try:
                env = self._q.get(timeout=0.2)
            except queue.Empty:
                continue
            if self._handler is not None:
                try:
                    self._handler(env)
                except Exception:
                    log.exception("mqtt handler failed topic=%s", env.source_id)
            if self._producer is not None:
                self._producer.produce(
                    INGRESS_TOPIC,
                    key=env.source_id.encode(),
                    value=env.payload,
                )
                self.produced += 1
            self._q.task_done()

    def start_workers(self) -> None:
        for i in range(self._workers):
            t = threading.Thread(target=self._worker_loop, name=f"ingest-w{i}", daemon=True)
            t.start()
            self._threads.append(t)

    def stop(self) -> None:
        self._stop.set()
        if self._client is not None:
            try:
                self._client.loop_stop()
                self._client.disconnect()
            except Exception as e:
                log.debug("mqtt disconnect: %s", e)
        if self._producer is not None and hasattr(self._producer, "flush"):
            self._producer.flush()

    def connect_and_loop(self) -> None:
        from ingestion.mqtt_transport import build_client, load_dotenv

        load_dotenv()
        client = build_client(self.client_id, clean_session=False)
        client.max_inflight_messages_set(1000)
        client.max_queued_messages_set(0)
        client.reconnect_delay_set(min_delay=1, max_delay=30)

        def _on_connect(_c, _u, _flags, rc, properties=None):
            if rc == 0:
                client.subscribe(self._subscribe_topic(), qos=1)
                log.info("mqtt connected %s:%s sub=%s", self.host, self.port, self._subscribe_topic())
            else:
                log.warning("mqtt CONNACK rc=%s", rc)

        def _on_message(_c, _u, msg):
            self.on_message_bytes(msg.payload, msg.topic)

        client.on_connect = _on_connect
        client.on_message = _on_message
        self._client = client
        self.start_workers()
        client.connect(self.host, self.port, keepalive=30)
        try:
            client.loop_forever()
        except KeyboardInterrupt:
            log.info("mqtt ingest stopped")
            self.stop()
