"""Unit tests for kafka_io: config + commit order (mocked, no broker)."""

from __future__ import annotations

import importlib
import sys
from unittest.mock import MagicMock, patch

from common.kafka_io import (
    PRODUCER_CONF,
    BatchConsumer,
    SafeProducer,
    make_consumer,
    make_producer,
)


def test_linger_ms_is_five():
    assert PRODUCER_CONF["linger.ms"] == 5
    assert PRODUCER_CONF["acks"] == "all"
    assert PRODUCER_CONF["enable.idempotence"] is True
    assert PRODUCER_CONF["compression.type"] == "lz4"


def test_no_kafka_python_import():
    mods = [n for n in sys.modules if n == "kafka" or n.startswith("kafka.")]
    assert mods == []
    src = importlib.import_module("common.kafka_io")
    text = open(src.__file__, encoding="utf-8").read()
    assert "from kafka" not in text
    assert "import kafka " not in text
    assert "from kafka import" not in text


def test_process_and_commit_order():
    consumer = MagicMock()
    msg = MagicMock()
    msg.error.return_value = None
    consumer.consume.return_value = [msg]
    bc = BatchConsumer(consumer)
    order: list[str] = []

    def handler(_batch):
        order.append("handler")

    def flush_sinks():
        order.append("flush")

    def commit(**_kwargs):
        order.append("commit")

    consumer.commit.side_effect = commit
    n = bc.process_and_commit(handler, flush_sinks, n=10, timeout=0.1)
    assert n == 1
    assert order == ["handler", "flush", "commit"]


def test_process_and_commit_empty_does_not_commit():
    consumer = MagicMock()
    consumer.consume.return_value = []
    bc = BatchConsumer(consumer)
    n = bc.process_and_commit(lambda b: None, lambda: None)
    assert n == 0
    consumer.commit.assert_not_called()


@patch("common.kafka_io.Producer")
def test_make_producer_passes_linger(mock_prod):
    make_producer(bootstrap="localhost:19092")
    conf = mock_prod.call_args[0][0]
    assert conf["linger.ms"] == 5
    assert conf["bootstrap.servers"] == "localhost:19092"


@patch("common.kafka_io.Consumer")
def test_make_consumer_manual_commit_and_sticky(mock_cons):
    instance = mock_cons.return_value
    make_consumer("g1", ["iot.raw"])
    conf = mock_cons.call_args[0][0]
    assert conf["enable.auto.commit"] is False
    assert conf["partition.assignment.strategy"] == "cooperative-sticky"
    instance.subscribe.assert_called_once()


@patch("common.kafka_io.Producer")
def test_safe_producer_polls_and_flush_on_exit(mock_prod):
    inner = mock_prod.return_value
    with SafeProducer(bootstrap="x:9092") as sp:
        sp.produce("iot.raw", key=b"e1", value=b"{}")
    inner.produce.assert_called()
    inner.poll.assert_called_with(0)
    inner.flush.assert_called()
