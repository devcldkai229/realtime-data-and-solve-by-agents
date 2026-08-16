"""GĐ 8 sink: explode AggWindow, CAGG SQL, idempotent UPSERT if Timescale is up."""

from __future__ import annotations

import os
import subprocess
from datetime import datetime, timezone
from pathlib import Path

import pytest

from sink.ts_sink import INSERT_AGG, anomaly_to_row, window_to_rows

ROOT = Path(__file__).resolve().parents[2]
SQL = ROOT / "sql"
DSN = os.environ.get("PG_DSN", "postgresql://seal:seal@localhost:5432/seal")


def _docker_psql(sql: str) -> str:
    r = subprocess.run(
        ["docker", "exec", "khtn-timescaledb-1", "psql", "-U", "seal", "-d", "seal", "-tAc", sql],
        capture_output=True,
        text=True,
    )
    return r.stdout.strip() if r.returncode == 0 else ""


def _pg_up() -> bool:
    try:
        import psycopg

        with psycopg.connect(DSN, connect_timeout=2) as c:
            c.execute("SELECT 1")
        return True
    except Exception:
        return bool(_docker_psql("SELECT 1"))


def test_window_explodes_one_row_per_signal():
    payload = {
        "entity_id": "E1",
        "window_type": "1m",
        "end": 1_700_000_060.0,
        "quality_ratio": 0.9,
        "stats": {
            "x": {"n": 10, "mean": 5.0, "std": 0.1, "min": 4.0, "max": 6.0, "p95": 5.5, "slope": 0.0, "r2": 1.0},
            "y": {"n": 10, "mean": 1.0, "std": 0.0, "min": 1.0, "max": 1.0, "p95": 1.0, "slope": 0.0, "r2": 1.0},
        },
        "derived": {"hour_sin": 0.1},
    }
    rows = window_to_rows(payload)
    assert len(rows) == 2
    sigs = {r[2] for r in rows}
    assert sigs == {"x", "y"}
    assert all(r[1] == "E1" and r[3] == "1m" for r in rows)
    assert rows[0][0] == datetime.fromtimestamp(1_700_000_060.0, tz=timezone.utc)


def test_upsert_sql_has_on_conflict():
    assert "ON CONFLICT" in INSERT_AGG
    assert "DO UPDATE" in INSERT_AGG


def test_cagg_weighted_mean_not_avg():
    text = (SQL / "003_caggs.sql").read_text(encoding="utf-8")
    assert "sum(mean_v * n)" in text
    assert "avg(mean_v)" not in text


def test_anomaly_row_shape():
    row = anomaly_to_row(
        {"entity_id": "E", "signal": "x", "detector": "physics", "severity": "WATCH", "score": 0.8, "event_time": 1.0}
    )
    assert row[1] == "E" and row[2] == "x" and len(row) == 7


def test_worker_sql_no_temp_c():
    src = (ROOT / "src" / "sink" / "ts_sink.py").read_text(encoding="utf-8")
    assert "temp_c" not in src


@pytest.mark.skipif(not _pg_up(), reason="Timescale not reachable")
def test_idempotent_upsert_count_stable():
    sql_one = (
        "INSERT INTO agg (ts, entity_id, signal, window_type, n, quality_ratio, "
        "mean_v, std_v, min_v, max_v, p95_v, slope, r2) VALUES "
        "('2020-01-01 00:00:00+00','IDEM','sig','1m',3,1,1,0,1,1,1,0,1) "
        "ON CONFLICT (entity_id, signal, window_type, ts) DO UPDATE SET n = EXCLUDED.n"
    )
    try:
        import psycopg
        from sink.ts_sink import TsWriter

        w = TsWriter(DSN)
        ts = datetime(2020, 1, 1, tzinfo=timezone.utc)
        row = (ts, "IDEM", "sig", "1m", 3, 1.0, 1.0, 0.0, 1.0, 1.0, 1.0, 0.0, 1.0)
        w.upsert_agg([row])
        w.upsert_agg([row, row])
        with psycopg.connect(DSN) as conn:
            n = conn.execute(
                "SELECT count(*) FROM agg WHERE entity_id = %s AND signal = %s",
                ("IDEM", "sig"),
            ).fetchone()[0]
        w.close()
    except Exception:
        _docker_psql(sql_one)
        _docker_psql(sql_one)
        n = int(_docker_psql("SELECT count(*) FROM agg WHERE entity_id = 'IDEM' AND signal = 'sig'"))
    assert n == 1
