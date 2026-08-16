"""Timescale sink: Kafka agg/anomaly → UPSERT. Offset after Postgres commit."""

from __future__ import annotations

import json
import logging
import os
import time
from datetime import datetime, timezone
from typing import Any, Sequence

from common.kafka_io import BatchConsumer, SafeProducer, make_consumer

log = logging.getLogger(__name__)

AGG_TOPICS = ("iot.agg.1m", "iot.agg.5m")
ANOMALY_TOPIC = "iot.anomaly"
RETRY_TOPIC = "iot.retry.5s"
DLQ_TOPIC = "iot.dlq"
GROUP = "ts-sink"
FLUSH_ROWS = 500
FLUSH_S = 2.0
PAGE_SIZE = 1000
MAX_ATTEMPT = 3

DEFAULT_DSN = os.environ.get("PG_DSN", "postgresql://seal:seal@localhost:5432/seal")

INSERT_AGG = """
INSERT INTO agg (
  ts, entity_id, signal, window_type, n, quality_ratio,
  mean_v, std_v, min_v, max_v, p95_v, slope, r2
) VALUES %s
ON CONFLICT (entity_id, signal, window_type, ts) DO UPDATE SET
  n = EXCLUDED.n,
  quality_ratio = EXCLUDED.quality_ratio,
  mean_v = EXCLUDED.mean_v,
  std_v = EXCLUDED.std_v,
  min_v = EXCLUDED.min_v,
  max_v = EXCLUDED.max_v,
  p95_v = EXCLUDED.p95_v,
  slope = EXCLUDED.slope,
  r2 = EXCLUDED.r2
"""

INSERT_ANOM = """
INSERT INTO anomalies (ts, entity_id, signal, detector, severity, score, extra)
VALUES %s
ON CONFLICT (entity_id, signal, detector, ts) DO UPDATE SET
  severity = EXCLUDED.severity,
  score = EXCLUDED.score,
  extra = EXCLUDED.extra
"""

_ROW_PH = "(" + ",".join(["%s"] * 13) + ")"
_ANOM_PH = "(" + ",".join(["%s"] * 7) + ")"


def execute_values(cur: Any, query: str, rows: Sequence[tuple], *, page_size: int = PAGE_SIZE, template: str) -> None:
    """psycopg3 stand-in for psycopg2.extras.execute_values (page_size batches)."""
    if not rows:
        return
    for i in range(0, len(rows), page_size):
        chunk = rows[i : i + page_size]
        placeholders = ",".join([template] * len(chunk))
        sql = query.replace("%s", placeholders, 1)
        flat: list[Any] = [v for row in chunk for v in row]
        cur.execute(sql, flat)


def _ts(epoch: float) -> datetime:
    return datetime.fromtimestamp(float(epoch), tz=timezone.utc)


def window_to_rows(payload: dict[str, Any]) -> list[tuple]:
    stats = payload.get("stats") or {}
    eid = str(payload.get("entity_id") or "")
    wt = str(payload.get("window_type") or "1m")
    end = payload.get("end") or payload.get("start") or 0.0
    ts = _ts(float(end))
    qr = float(payload.get("quality_ratio") or 1.0)
    rows: list[tuple] = []
    for sig, st in stats.items():
        if not isinstance(st, dict):
            continue
        n = int(st.get("n") or 0)
        mn = st.get("min", st.get("min_v"))
        mx = st.get("max", st.get("max_v"))
        rows.append(
            (
                ts,
                eid,
                str(sig),
                wt,
                n,
                qr,
                float(st.get("mean") or 0.0),
                float(st.get("std") or 0.0),
                float(mn if mn is not None else 0.0),
                float(mx if mx is not None else 0.0),
                float(st.get("p95") or 0.0),
                float(st.get("slope") or 0.0),
                float(st.get("r2") or 0.0),
            )
        )
    return rows


def anomaly_to_row(payload: dict[str, Any]) -> tuple:
    et = float(payload.get("event_time") or payload.get("emitted_at") or time.time())
    extra = payload.get("extra")
    if extra is not None and not isinstance(extra, str):
        extra = json.dumps(extra)
    return (
        _ts(et),
        str(payload.get("entity_id") or ""),
        str(payload.get("signal") or ""),
        str(payload.get("detector") or ""),
        str(payload.get("severity") or ""),
        float(payload.get("score") or 0.0),
        extra,
    )


def unwrap_retry(raw: bytes) -> tuple[str, dict, int]:
    d = json.loads(raw)
    if isinstance(d, dict) and "payload" in d and "attempt" in d:
        return str(d.get("src_topic") or ""), d["payload"], int(d.get("attempt") or 0)
    return "", d, 0


class TsWriter:
    def __init__(self, dsn: str = DEFAULT_DSN) -> None:
        from psycopg_pool import ConnectionPool

        kwargs: dict[str, Any] = {
            "min_size": 1,
            "max_size": 4,
            "timeout": 8.0,
            "reconnect_timeout": 2.0,
        }
        dsn_q = dsn if "connect_timeout" in dsn else (
            dsn + ("&" if "?" in dsn else "?") + "connect_timeout=3"
        )
        self.pool = ConnectionPool(dsn_q, **kwargs)
        self.pool.open()

    def upsert_agg(self, rows: Sequence[tuple]) -> None:
        if not rows:
            return
        with self.pool.connection() as conn:
            with conn.cursor() as cur:
                execute_values(cur, INSERT_AGG, rows, template=_ROW_PH)
            conn.commit()

    def upsert_anomalies(self, rows: Sequence[tuple]) -> None:
        if not rows:
            return
        with self.pool.connection() as conn:
            with conn.cursor() as cur:
                execute_values(cur, INSERT_ANOM, rows, template=_ANOM_PH)
            conn.commit()

    def close(self) -> None:
        self.pool.close()


class SinkBuffer:
    def __init__(self, writer: TsWriter) -> None:
        self.writer = writer
        self.agg: list[tuple] = []
        self.anom: list[tuple] = []
        self._t0 = time.time()

    def add_agg(self, rows: Sequence[tuple]) -> None:
        self.agg.extend(rows)

    def add_anom(self, row: tuple) -> None:
        self.anom.append(row)

    def should_flush(self) -> bool:
        n = len(self.agg) + len(self.anom)
        return n >= FLUSH_ROWS or (n > 0 and time.time() - self._t0 >= FLUSH_S)

    def flush(self) -> None:
        if self.agg:
            self.writer.upsert_agg(self.agg)
            self.agg.clear()
        if self.anom:
            self.writer.upsert_anomalies(self.anom)
            self.anom.clear()
        self._t0 = time.time()


def _route_fail(producer: SafeProducer, msgs: list, err: Exception) -> None:
    for m in msgs:
        src = m.topic()
        try:
            topic, payload, attempt = unwrap_retry(m.value() or b"{}")
            if not payload:
                payload = json.loads(m.value() or b"{}")
            src_topic = topic or src
        except (ValueError, TypeError):
            payload = {"raw": (m.value() or b"").decode("utf-8", "replace")}
            src_topic = src
            attempt = 0
        attempt += 1
        body = json.dumps(
            {"src_topic": src_topic, "payload": payload, "attempt": attempt, "reason": str(err)}
        ).encode()
        dest = DLQ_TOPIC if attempt >= MAX_ATTEMPT else RETRY_TOPIC
        producer.produce(dest, value=body, key=m.key())


def run_forever(dsn: str = DEFAULT_DSN) -> None:
    logging.basicConfig(level=logging.INFO)
    writer = TsWriter(dsn)
    buf = SinkBuffer(writer)
    producer = SafeProducer()
    consumer = make_consumer(GROUP, [*AGG_TOPICS, ANOMALY_TOPIC, RETRY_TOPIC])
    batch = BatchConsumer(consumer)
    pending: list = []

    def handler(msgs) -> None:
        pending.clear()
        pending.extend(msgs)
        for m in msgs:
            topic = m.topic()
            raw = m.value() or b"{}"
            try:
                if topic == RETRY_TOPIC:
                    src, payload, _attempt = unwrap_retry(raw)
                    topic = src or topic
                else:
                    payload = json.loads(raw)
                if topic in AGG_TOPICS or topic.endswith(".1m") or topic.endswith(".5m"):
                    buf.add_agg(window_to_rows(payload))
                elif topic == ANOMALY_TOPIC:
                    buf.add_anom(anomaly_to_row(payload))
            except (ValueError, TypeError, KeyError) as e:
                producer.produce(
                    DLQ_TOPIC,
                    value=json.dumps({"reason": f"parse:{e}", "raw": raw.decode("utf-8", "replace")}).encode(),
                    key=m.key(),
                )
        if buf.should_flush():
            buf.flush()

    def flush_sinks() -> None:
        try:
            buf.flush()
        except Exception as e:
            log.exception("postgres flush failed")
            _route_fail(producer, pending, e)
            buf.agg.clear()
            buf.anom.clear()
        producer.flush()

    try:
        while True:
            n = batch.process_and_commit(handler, flush_sinks, n=500, timeout=1.0)
            if n == 0 and (buf.agg or buf.anom) and buf.should_flush():
                flush_sinks()
    finally:
        try:
            buf.flush()
        except Exception as e:
            log.debug("final flush skipped: %s", e)
        producer.flush()
        writer.close()
        consumer.close()


def main() -> None:
    run_forever()


if __name__ == "__main__":
    main()
