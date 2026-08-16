"""Sniffer heuristics on fixed mock payloads (no broker)."""

from __future__ import annotations

import time

from sniff import analyze_messages, write_pack


def _row(payload: dict, ingested: float | None = None) -> dict:
    return {
        "payload": payload,
        "raw": b"{}",
        "topic": f"telemetry/{payload['device']['id']}",
        "ingestion_ts": ingested if ingested is not None else payload["ts"] + 0.05,
    }


def test_sniff_guesses_entity_and_event_time(tmp_path):
    t0 = 1_700_000_000.0
    rows = []
    for i in range(20):
        ts = t0 + i
        rows.append(
            _row(
                {
                    "device": {"id": f"STN_{i % 5:02d}"},
                    "ts": ts,
                    "seq": i,
                    "data": {"temperature": 30.0 + i * 0.01, "humidity": 80.0},
                }
            )
        )
    result = analyze_messages(rows)
    assert result["entity_path"] == "$.device.id"
    assert result["time_path"] == "$.ts"
    assert result["time_unit"] == "s"
    assert result["delta_p99"] is not None
    assert abs(result["delta_p99"] - 0.05) < 0.02

    write_pack(result, str(tmp_path))
    assert (tmp_path / "signals.yaml").exists()
    assert (tmp_path / "mapping.yaml").exists()
    assert (tmp_path / "entities.yaml").exists()
    report = (tmp_path / "sniff_report.md").read_text(encoding="utf-8")
    assert "delta" in report.lower()
    assert "$.device.id" in report


def test_sniff_iso_timestamp():
    rows = [
        {
            "payload": {
                "station_id": "STN_A",
                "timestamp": "2026-08-15T12:00:00+00:00",
                "temp_c": 31.0,
            },
            "raw": b"",
            "topic": "telemetry/STN_A",
            "ingestion_ts": time.time(),
        }
    ]
    result = analyze_messages(rows)
    assert result["entity_path"] == "$.station_id"
    assert result["time_path"] == "$.timestamp"
    assert result["time_unit"] == "iso8601"
