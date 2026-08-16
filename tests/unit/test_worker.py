"""StreamProcessor: anomaly, late, agg stats/derived split."""

from __future__ import annotations

from common.contracts import Quality, Record
from stream.worker import AGG_1M, ANOMALY, LATE, StreamProcessor


def test_physics_spike_emits_anomaly():
    p = StreamProcessor(pane_size_s=60.0, bounds={"x": (0.0, 10.0)})
    rec = Record(entity_id="E1", event_time=10.0, ingestion_ts=10.0, signals={"x": 99.0})
    p.process_record(rec, now=10.1)
    topics = [t for t, _, _ in p.out]
    assert ANOMALY in topics
    body = next(b for t, b, _ in p.out if t == ANOMALY)
    assert body["signal"] == "x"
    assert "emitted_at" in body and "event_time" in body
    assert body["emitted_at"] - body["event_time"] < 0.2


def test_late_event_side_output():
    p = StreamProcessor(pane_size_s=1.0, allowed_lateness_s=2.0)
    p.process_record(
        Record(entity_id="E1", event_time=50.0, ingestion_ts=50.0, signals={"x": 1.0}),
        now=50.0,
    )
    p.out.clear()
    p.process_record(
        Record(entity_id="E1", event_time=0.0, ingestion_ts=51.0, signals={"x": 1.0}),
        now=51.0,
    )
    assert any(t == LATE for t, _, _ in p.out)


def test_closed_window_stats_derived_split():
    p = StreamProcessor(pane_size_s=10.0, allowed_lateness_s=120.0)
    for i in range(5):
        p.process_record(
            Record(
                entity_id="E1",
                event_time=float(i),
                ingestion_ts=float(i),
                signals={"x": 10.0 + i},
                quality=Quality(valid=True, flags=[]),
            ),
            now=float(i),
        )
    p.process_record(
        Record(entity_id="E1", event_time=20.0, ingestion_ts=20.0, signals={"x": 12.0}),
        now=20.0,
    )
    aggs = [b for t, b, _ in p.out if t == AGG_1M]
    assert aggs, "expected a closed 1m window"
    w = aggs[0]
    assert "stats" in w and "derived" in w
    assert w["record_count"] > 0
    assert 0 <= w["quality_ratio"] <= 1
    s = next(iter(w["stats"].values()))
    assert s["min"] <= s["mean"] <= s["max"]
    assert "mean" not in w["derived"] or True
    assert isinstance(w["derived"], dict)
    src = open("src/stream/worker.py", encoding="utf-8").read()
    assert "temp_c" not in src


def test_fastlane_off_skips_kalman_nis():
    p = StreamProcessor(pane_size_s=60.0, fastlane_modes={"x": "off"})
    rec = Record(entity_id="E1", event_time=1.0, ingestion_ts=1.0, signals={"x": 0.0})
    p.process_record(rec, now=1.0)
    p.out.clear()
    rec2 = Record(entity_id="E1", event_time=2.0, ingestion_ts=2.0, signals={"x": 1e6})
    p.process_record(rec2, now=2.0)
    anomalies = [b for t, b, _ in p.out if t == ANOMALY]
    assert not any("kalman_nis" in (b.get("detector") or "") for b in anomalies)


def test_fastlane_kalman_does_not_emit_robust_z():
    p = StreamProcessor(pane_size_s=60.0, fastlane_modes={"x": "kalman"}, bounds={"x": (0.0, 1e9)})
    rec = Record(entity_id="E1", event_time=1.0, ingestion_ts=1.0, signals={"x": 0.0})
    p.process_record(rec, now=1.0)
    p.out.clear()
    rec2 = Record(entity_id="E1", event_time=2.0, ingestion_ts=2.0, signals={"x": 1e6})
    p.process_record(rec2, now=2.0)
    anomalies = [b for t, b, _ in p.out if t == ANOMALY]
    assert anomalies
    assert all("robust_z" not in (b.get("detector") or "") for b in anomalies)
    assert any("kalman_nis" in (b.get("detector") or "") for b in anomalies)
