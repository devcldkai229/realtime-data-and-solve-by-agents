"""DQ gate: 8 checks, each with a positive and negative case."""

from __future__ import annotations

import pytest

from common.contracts import Quality, Record
from ingestion.quality_gate import QualityGate


def _rec(**kwargs) -> Record:
    base = dict(
        entity_id="E1",
        event_time=1_700_000_000.0,
        ingestion_ts=1_700_000_001.0,
        seq=1,
        signals={"temp_c": 25.0},
        quality=Quality(),
    )
    base.update(kwargs)
    return Record(**base)


def test_out_of_range_pos_neg():
    g = QualityGate(bounds={"temp_c": (0.0, 50.0)})
    rec, action, _ = g.check(_rec(signals={"temp_c": 25.0}))
    assert "OUT_OF_RANGE" not in rec.quality.flags and action == "ok"
    rec, action, _ = g.check(_rec(signals={"temp_c": 99.0}))
    assert "OUT_OF_RANGE" in rec.quality.flags and action == "ok"


def test_stuck_at_pos_neg():
    g = QualityGate(stuck_n=4)
    for _ in range(4):
        rec, _, _ = g.check(_rec(signals={"temp_c": 10.0}))
    assert "STUCK_AT" in rec.quality.flags
    g2 = QualityGate(stuck_n=4)
    rec = None
    for i in range(4):
        rec, _, _ = g2.check(_rec(signals={"temp_c": 10.0 + i}))
    assert rec and "STUCK_AT" not in rec.quality.flags


def test_impossible_rate_pos_neg():
    g = QualityGate(max_rate={"temp_c": 1.0})
    g.check(_rec(event_time=100.0, signals={"temp_c": 10.0}))
    rec, _, _ = g.check(_rec(event_time=101.0, signals={"temp_c": 10.2}))
    assert "IMPOSSIBLE_RATE" not in rec.quality.flags
    rec, _, _ = g.check(_rec(event_time=102.0, signals={"temp_c": 50.0}))
    assert "IMPOSSIBLE_RATE" in rec.quality.flags


def test_seq_gap_pos_neg():
    g = QualityGate()
    g.check(_rec(seq=1))
    rec, _, _ = g.check(_rec(seq=2))
    assert "SEQ_GAP" not in rec.quality.flags
    rec, _, _ = g.check(_rec(seq=9))
    assert "SEQ_GAP" in rec.quality.flags


def test_clock_skew_pos_neg():
    g = QualityGate(clock_skew_s=5.0)
    rec, _, _ = g.check(_rec(event_time=100.0, ingestion_ts=101.0))
    assert "CLOCK_SKEW" not in rec.quality.flags
    rec, _, _ = g.check(_rec(event_time=100.0, ingestion_ts=200.0))
    assert "CLOCK_SKEW" in rec.quality.flags


def test_future_event_time_clamped():
    g = QualityGate(clock_skew_s=5.0)
    rec, action, _ = g.check(_rec(event_time=9_999_999_999.0, ingestion_ts=1_700_000_001.0))
    assert action == "ok"
    assert "EVENT_TIME_IN_FUTURE" in rec.quality.flags
    assert rec.event_time == pytest.approx(1_700_000_001.0)


def test_too_old_event_time_clamped():
    g = QualityGate()
    rec, action, _ = g.check(
        _rec(event_time=1_700_000_000.0 - 200_000.0, ingestion_ts=1_700_000_000.0)
    )
    assert action == "ok"
    assert "EVENT_TIME_TOO_OLD" in rec.quality.flags
    assert rec.event_time == pytest.approx(1_700_000_000.0)


def test_dedup_pos_neg():
    g = QualityGate()
    rec, action, _ = g.check(_rec(), msg_id="m1")
    assert action == "ok"
    rec, action, reason = g.check(_rec(), msg_id="m1")
    assert action == "drop" and reason == "duplicate"


def test_missing_entity_or_signals_dlq_pos_neg():
    g = QualityGate()
    rec, action, reason = g.check(_rec())
    assert action == "ok"
    rec, action, reason = g.check(_rec(entity_id=""))
    assert action == "dlq" and reason == "missing_entity_id"
    rec, action, reason = g.check(_rec(signals={}))
    assert action == "dlq" and reason == "all_signals_null"


def test_cross_signal_pos_neg():
    g = QualityGate(cross_rules=[{"a": "humidity", "b": "radiation", "op": "both_high", "a_min": 90, "b_min": 500}])
    rec, _, _ = g.check(_rec(signals={"humidity": 50.0, "radiation": 100.0, "temp_c": 25.0}))
    assert "CROSS_SIGNAL_CONFLICT" not in rec.quality.flags
    rec, _, _ = g.check(_rec(signals={"humidity": 99.0, "radiation": 700.0, "temp_c": 25.0}))
    assert "CROSS_SIGNAL_CONFLICT" in rec.quality.flags
