"""Kafka I/O via confluent_kafka (librdkafka). Do not use the kafka package.

Producer defaults match §7.4: linger.ms=5, lz4, acks=all, idempotent.
Consumer: cooperative-sticky, manual commit after sinks flush.
"""

from __future__ import annotations

import os
from collections.abc import Callable, Iterable, Sequence
from typing import Any

from confluent_kafka import Consumer, KafkaError, KafkaException, Producer, TopicPartition

DEFAULT_BOOTSTRAP = os.environ.get("KAFKA_BOOTSTRAP", "localhost:19092")

PRODUCER_CONF: dict[str, Any] = {
    "acks": "all",
    "linger.ms": 5,
    "batch.size": 131072,
    "compression.type": "lz4",
    "enable.idempotence": True,
    "delivery.timeout.ms": 30000,
    "queue.buffering.max.messages": 500000,
}


def make_producer(bootstrap: str | None = None, **overrides: Any) -> Producer:
    conf = {
        "bootstrap.servers": bootstrap or DEFAULT_BOOTSTRAP,
        **PRODUCER_CONF,
        **overrides,
    }
    return Producer(conf)


def make_consumer(
    group_id: str,
    topics: Sequence[str],
    bootstrap: str | None = None,
    on_assign: Callable | None = None,
    on_revoke: Callable | None = None,
    **overrides: Any,
) -> Consumer:
    conf = {
        "bootstrap.servers": bootstrap or DEFAULT_BOOTSTRAP,
        "group.id": group_id,
        "enable.auto.commit": False,
        "partition.assignment.strategy": "cooperative-sticky",
        "max.poll.interval.ms": 300000,
        "auto.offset.reset": "earliest",
        **overrides,
    }
    consumer = Consumer(conf)
    sub_kw: dict[str, Any] = {}
    if on_assign is not None:
        sub_kw["on_assign"] = on_assign
    if on_revoke is not None:
        sub_kw["on_revoke"] = on_revoke
    consumer.subscribe(list(topics), **sub_kw)
    return consumer


class SafeProducer:
    """Produce + poll(0); count delivery errors; flush on exit."""

    __slots__ = ("_producer", "delivery_errors", "delivered")

    def __init__(
        self,
        producer: Producer | None = None,
        bootstrap: str | None = None,
        **kwargs: Any,
    ) -> None:
        self._producer = producer or make_producer(bootstrap=bootstrap, **kwargs)
        self.delivery_errors = 0
        self.delivered = 0

    def _on_delivery(self, err: KafkaError | None, _msg: Any) -> None:
        if err is not None:
            self.delivery_errors += 1
        else:
            self.delivered += 1

    def produce(
        self,
        topic: str,
        value: bytes | str | None = None,
        key: bytes | str | None = None,
        **kwargs: Any,
    ) -> None:
        self._producer.produce(
            topic,
            value=value,
            key=key,
            on_delivery=self._on_delivery,
            **kwargs,
        )
        self._producer.poll(0)

    def flush(self, timeout: float = 10.0) -> int:
        return self._producer.flush(timeout)

    def __enter__(self) -> SafeProducer:
        return self

    def __exit__(self, *exc: Any) -> None:
        self.flush()

    @property
    def producer(self) -> Producer:
        return self._producer


class BatchConsumer:
    """Consume batches; commit only after handler and sinks succeed."""

    __slots__ = ("_consumer",)

    def __init__(self, consumer: Consumer) -> None:
        self._consumer = consumer

    def consume(self, n: int, timeout: float = 1.0) -> list[Any]:
        msgs = self._consumer.consume(num_messages=n, timeout=timeout)
        return [m for m in msgs if m is not None and m.error() is None]

    def process_and_commit(
        self,
        handler: Callable[[list[Any]], None],
        flush_sinks: Callable[[], None],
        n: int = 500,
        timeout: float = 1.0,
    ) -> int:
        """Order is mandatory: process → flush sinks → commit. Never invert."""
        batch = self.consume(n, timeout=timeout)
        if not batch:
            return 0
        handler(batch)
        flush_sinks()
        self._consumer.commit(asynchronous=False)
        return len(batch)

    @property
    def consumer(self) -> Consumer:
        return self._consumer


def get_lag(consumer: Consumer, topic: str) -> dict[int, int]:
    """High watermark minus committed (or current) position per partition."""
    md = consumer.list_topics(topic, timeout=5.0)
    if topic not in md.topics:
        raise KafkaException(f"unknown topic {topic}")
    tmeta = md.topics[topic]
    lags: dict[int, int] = {}
    for pid in tmeta.partitions:
        tp = TopicPartition(topic, pid)
        low, high = consumer.get_watermark_offsets(tp, timeout=5.0)
        committed = consumer.committed([tp], timeout=5.0)[0]
        offset = committed.offset if committed.offset is not None and committed.offset >= 0 else low
        lags[pid] = max(0, high - offset)
    return lags
