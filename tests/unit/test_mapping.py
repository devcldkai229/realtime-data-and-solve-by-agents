"""Mapping DSL unit tests: 7 timestamps, fallback, transform, raw_extra."""

from __future__ import annotations

from datetime import datetime, timezone

from pathlib import Path

from ingestion.mapping import MappingEngine, expand_payloads, parse_event_time
from mqtt_mock import payload_v1, payload_v2, payload_v3

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"

SPEC = {
    "entity_id": {"from": "$.device.id", "fallback": "topic_tail"},
    "event_time": {"from": "$.ts", "format": "auto", "fallback": "ingestion_ts"},
    "seq": {"from": "$.seq"},
    "signals": {
        "temp_c": {"from": "$.data.temperature"},
        "pressure_hpa": {"from": "$.data.press_pa", "transform": "x * 0.01"},
    },
    "raw_extra": "*",
}


def _eng(**over):
    spec = dict(SPEC)
    spec.update(over)
    return MappingEngine(spec)


def test_epoch_seconds():
    assert parse_event_time(1_700_000_000.0, fmt="auto") == 1_700_000_000.0


def test_epoch_milliseconds():
    assert parse_event_time(1_700_000_000_000, fmt="auto") == 1_700_000_000.0


def test_epoch_microseconds():
    assert parse_event_time(1_700_000_000_000_000, fmt="auto") == 1_700_000_000.0


def test_iso8601_z():
    ts = parse_event_time("2024-01-15T12:00:00Z", fmt="iso8601")
    assert ts == datetime(2024, 1, 15, 12, 0, tzinfo=timezone.utc).timestamp()


def test_iso8601_offset():
    ts = parse_event_time("2024-01-15T19:00:00+07:00", fmt="iso8601")
    assert ts == datetime(2024, 1, 15, 12, 0, tzinfo=timezone.utc).timestamp()


def test_naive_assume_tz():
    ts = parse_event_time(
        "2024-01-15T12:00:00", fmt="auto", assume_tz="Asia/Ho_Chi_Minh"
    )
    aware = datetime(2024, 1, 15, 12, 0).replace(
        tzinfo=__import__("zoneinfo").ZoneInfo("Asia/Ho_Chi_Minh")
    )
    assert ts == aware.timestamp()


def test_strptime_pattern():
    ts = parse_event_time(
        "15/01/2024 12:00:00",
        fmt="strptime",
        strptime_pattern="%d/%m/%Y %H:%M:%S",
        assume_tz="UTC",
    )
    assert ts == datetime(2024, 1, 15, 12, 0, tzinfo=timezone.utc).timestamp()


def test_event_time_fallback_sets_no_event_time_flag():
    rec = _eng().apply({"device": {"id": "A"}}, ingestion_ts=1_700_000_010.0)
    assert rec.event_time == 1_700_000_010.0
    assert "NO_EVENT_TIME" in rec.quality.flags


def test_transform_pa_to_hpa():
    rec = _eng().apply(
        {
            "device": {"id": "A"},
            "ts": 1_700_000_000,
            "data": {"temperature": 31.0, "press_pa": 101325.0},
        },
        ingestion_ts=1_700_000_001.0,
    )
    assert rec.signals["pressure_hpa"] == 1013.25
    assert rec.signals["temp_c"] == 31.0


def test_raw_extra_keeps_unmapped_leaves():
    rec = _eng().apply(
        {
            "device": {"id": "A"},
            "ts": 1_700_000_000,
            "data": {"temperature": 31.0, "press_pa": 1000.0},
            "unknown_field_7": 42,
        },
        ingestion_ts=1_700_000_001.0,
    )
    assert rec.raw_extra.get("unknown_field_7") == 42
    assert rec.entity_id == "A"


def test_entity_id_fallback_topic_tail():
    rec = _eng().apply(
        {"ts": 1_700_000_000, "data": {"temperature": 1.0}},
        ingestion_ts=1.0,
        source_meta={"src_topic": "telemetry/STN_0099"},
    )
    assert rec.entity_id == "STN_0099"


def test_fixture_v1_device_id():
    rec = MappingEngine.from_yaml(str(FIXTURES / "mapping_v1.yaml")).apply(
        payload_v1("STN_0001", 1_700_000_000.0, 31.2, 70.0, 1),
        ingestion_ts=1_700_000_010.0,
    )
    assert rec.entity_id == "STN_0001"
    assert rec.event_time == 1_700_000_000.0
    assert rec.signals["temp_c"] == 31.2


def test_fixture_v2_station_iso():
    rec = MappingEngine.from_yaml(str(FIXTURES / "mapping_v2.yaml")).apply(
        payload_v2("STN_0002", 1_700_000_000.0, 22.0, 55.0, 2),
        ingestion_ts=1_700_000_010.0,
    )
    assert rec.entity_id == "STN_0002"
    assert rec.event_time == 1_700_000_000.0
    assert rec.signals["humidity_pct"] == 55.0


def test_fixture_v3_machine_ms():
    rec = MappingEngine.from_yaml(str(FIXTURES / "mapping_v3.yaml")).apply(
        payload_v3("STN_0003", 1_700_000_000.0, 18.5, 40.0, 3),
        ingestion_ts=1_700_000_010.0,
    )
    assert rec.entity_id == "STN_0003"
    assert rec.event_time == 1_700_000_000.0
    assert rec.site == "hcm"
    assert rec.signals["temp_c"] == 18.5


def test_expand_btc_devices_array():
    rows = expand_payloads(
        {
            "timestamp": "2026-08-16T02:17:33.095Z",
            "devices": [
                {"deviceCode": "MOTOR_01", "metrics": {"vibration": 3.5}},
                {"deviceCode": "GAS_01", "metrics": {"gas": 12.0}},
            ],
        }
    )
    assert len(rows) == 2
    assert rows[0]["device_code"] == "MOTOR_01"
    assert rows[0]["data"]["vibration"] == 3.5
    rec = MappingEngine.from_yaml("domain_pack/mapping.yaml").apply(
        rows[0], ingestion_ts=1.0, source_meta={"src_topic": "hackathon/winfast/test/telemetry"}
    )
    assert rec.entity_id == "MOTOR_01"
    assert rec.signals["vibration"] == 3.5
