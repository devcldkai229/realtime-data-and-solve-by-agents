"""Normalizer: sanitize_event_time early + factory envelope."""

from __future__ import annotations

import json
import time

from common.devices import DeviceRegistry
from common.freshness import IntervalTracker
from common.quality import is_trusted
from ingestion.mapping import MappingEngine
from ingestion.normalizer import process_message, sanitize_event_time
from ingestion.quality_gate import QualityGate


def test_sanitize_future_event_time():
    now = time.time()
    et, flags = sanitize_event_time(9_999_999_999.0, now)
    assert et <= now + 60
    assert et == now
    assert "EVENT_TIME_IN_FUTURE" in flags


def test_sanitize_too_old_event_time():
    now = 1_700_000_000.0
    et, flags = sanitize_event_time(now - 200_000.0, now)
    assert et == now
    assert "EVENT_TIME_TOO_OLD" in flags


def test_sanitize_ok_passthrough():
    now = 1_700_000_000.0
    et, flags = sanitize_event_time(now - 5.0, now)
    assert et == now - 5.0
    assert flags == []


def _factory_engine() -> MappingEngine:
    return MappingEngine.from_yaml("domain_pack/mapping.yaml")


def test_process_factory_motor_payload():
    payload = {
        "device_code": "MOTOR_01",
        "device_type": "motor",
        "ts": 1_700_000_000.0,
        "seq": 1,
        "data": {"current": 18.0, "vibration": 2.1, "temperature": 62.0},
    }
    devices = DeviceRegistry.from_path("domain_pack/devices.yaml")
    tracker = IntervalTracker(registry=devices)
    topic, value, key = process_message(
        json.dumps(payload).encode(),
        ingestion_ts=1_700_000_001.0,
        src_topic="hackathon/khtn/test/telemetry",
        engine=_factory_engine(),
        gate=QualityGate(bounds=devices.quality_bounds()),
        tracker=tracker,
        devices=devices,
    )
    assert topic == "iot.raw"
    assert key == "MOTOR_01"
    rec = json.loads(value)
    assert rec["device_code"] == "MOTOR_01"
    assert rec["entity_id"] == "MOTOR_01"
    assert rec["metrics"]["vibration"] == 2.1
    assert rec["signals"]["current"] == 18.0
    assert rec["meta"]["freshness"]["level"] == "FRESH"


def test_process_poisoned_event_time_clamped_before_gate():
    payload = {
        "device_code": "GAS_01",
        "ts": 9_999_999_999.0,
        "seq": 2,
        "data": {"gas": 12.0},
    }
    topic, value, key = process_message(
        json.dumps(payload).encode(),
        ingestion_ts=1_700_000_001.0,
        src_topic="t",
        engine=_factory_engine(),
        gate=QualityGate(),
    )
    assert topic == "iot.raw"
    rec = json.loads(value)
    assert rec["event_time"] == 1_700_000_001.0
    assert "EVENT_TIME_IN_FUTURE" in rec["quality"]["flags"]
    assert rec["quality"]["valid"] is False
    assert not is_trusted(rec)


def test_seq_gap_is_not_blocking():
    from common.contracts import Quality, Record
    from common.quality import BLOCKING_FLAGS

    rec = Record(
        entity_id="LINE_01",
        event_time=1.0,
        ingestion_ts=1.0,
        signals={"voltage": 380.0},
        quality=Quality(valid=True, flags=["SEQ_GAP"]),
    )
    assert "SEQ_GAP" not in BLOCKING_FLAGS
    assert is_trusted(rec)


def test_process_btc_factory_batch():
    payload = {
        "timestamp": "2026-08-16T02:17:33.095Z",
        "epoch": 1786846653,
        "environment": "FACTORY",
        "teamCode": "WINFAST",
        "devices": [
            {"deviceCode": "MOTOR_01", "status": "ok", "metrics": {"current": 26.4, "vibration": 3.5, "temperature": 55.6}},
            {"deviceCode": "GAS_01", "status": "ok", "metrics": {"gas": 308.3}},
        ],
    }
    from ingestion.normalizer import process_all

    devices = DeviceRegistry.from_path("domain_pack/devices.yaml")
    rows = process_all(
        json.dumps(payload).encode(),
        ingestion_ts=1786846654.0,
        src_topic="hackathon/winfast/test/telemetry",
        engine=_factory_engine(),
        gate=QualityGate(bounds=devices.quality_bounds()),
        tracker=IntervalTracker(registry=devices),
        devices=devices,
    )
    by_id = {key: json.loads(value) for topic, value, key in rows if topic == "iot.raw"}
    assert set(by_id) >= {"MOTOR_01", "GAS_01"}
    assert by_id["MOTOR_01"]["signals"]["vibration"] == 3.5
    assert by_id["GAS_01"]["signals"]["gas"] == 308.3
    assert by_id["MOTOR_01"]["meta"]["src_topic"] == "hackathon/winfast/test/telemetry"


def test_missing_device_goes_dlq():
    payload = {"ts": 1_700_000_000.0, "data": {"gas": 1.0}}
    topic, value, _ = process_message(
        json.dumps(payload).encode(),
        ingestion_ts=1_700_000_001.0,
        src_topic="",
        engine=_factory_engine(),
        gate=QualityGate(),
    )
    assert topic == "iot.dlq"
    body = json.loads(value)
    assert body["reason"] == "missing_entity_id"


def test_device_specific_temperature_bounds():
    devices = DeviceRegistry.from_path("domain_pack/devices.yaml")
    gate = QualityGate(bounds=devices.quality_bounds())
    from common.contracts import Quality, Record

    motor_hot = Record(
        entity_id="MOTOR_01",
        event_time=1.0,
        ingestion_ts=1.0,
        signals={"temperature": 200.0},
        quality=Quality(),
    )
    rec, action, _ = gate.check(motor_hot)
    assert action == "ok"
    assert "OUT_OF_RANGE" in rec.quality.flags

    probe_ok = Record(
        entity_id="PROBE_01",
        event_time=1.0,
        ingestion_ts=1.0,
        signals={"temperature": 800.0},
        quality=Quality(),
    )
    rec, action, _ = gate.check(probe_ok)
    assert action == "ok"
    assert "OUT_OF_RANGE" not in rec.quality.flags
