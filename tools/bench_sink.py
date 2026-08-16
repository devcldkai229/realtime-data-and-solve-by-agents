#!/usr/bin/env python3
"""Benchmark UPSERT path. Expect > 20_000 rows/s."""

from __future__ import annotations

import argparse
import csv
import os
import subprocess
import tempfile
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

DSN = os.environ.get("PG_DSN", "postgresql://seal:seal@localhost:5432/seal")
CONTAINER = os.environ.get("TIMESCALE_CONTAINER", "khtn-timescaledb-1")


def bench_docker(n: int) -> float:
    base = datetime.now(timezone.utc) - timedelta(hours=3)
    with tempfile.NamedTemporaryFile("w", newline="", suffix=".csv", delete=False) as f:
        w = csv.writer(f)
        for i in range(n):
            ts = base + timedelta(milliseconds=i)
            w.writerow(
                [
                    ts.isoformat(),
                    f"E{i % 200}",
                    f"s{i % 20}",
                    "1m",
                    60,
                    1.0,
                    20.0 + (i % 5),
                    0.1,
                    10.0,
                    30.0,
                    25.0,
                    0.01,
                    0.9,
                ]
            )
        path = f.name
    subprocess.run(["docker", "cp", path, f"{CONTAINER}:/tmp/bench_sink.csv"], check=True)
    sql = """
CREATE TEMP TABLE agg_stage (LIKE agg INCLUDING DEFAULTS);
COPY agg_stage FROM '/tmp/bench_sink.csv' CSV;
INSERT INTO agg SELECT * FROM agg_stage
ON CONFLICT (entity_id, signal, window_type, ts) DO UPDATE SET
  n = EXCLUDED.n, mean_v = EXCLUDED.mean_v;
DROP TABLE agg_stage;
"""
    t0 = time.perf_counter()
    subprocess.run(
        ["docker", "exec", CONTAINER, "psql", "-U", "seal", "-d", "seal", "-v", "ON_ERROR_STOP=1", "-c", sql],
        check=True,
        capture_output=True,
        text=True,
    )
    elapsed = time.perf_counter() - t0
    Path(path).unlink(missing_ok=True)
    return n / elapsed if elapsed else 0.0


def bench_host(n: int) -> float:
    from sink.ts_sink import TsWriter

    writer = TsWriter(DSN)
    base = datetime.now(timezone.utc) - timedelta(hours=3)
    rows = []
    for i in range(n):
        ts = base + timedelta(milliseconds=i)
        rows.append(
            (ts, f"E{i % 200}", f"s{i % 20}", "1m", 60, 1.0, 20.0 + (i % 5), 0.1, 10.0, 30.0, 25.0, 0.01, 0.9)
        )
    t0 = time.perf_counter()
    writer.upsert_agg(rows)
    elapsed = time.perf_counter() - t0
    writer.close()
    return n / elapsed if elapsed else 0.0


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--rows", type=int, default=100_000)
    args = ap.parse_args()
    n = args.rows
    try:
        import psycopg

        with psycopg.connect(DSN, connect_timeout=2) as c:
            c.execute("SELECT 1")
        rate = bench_host(n)
        how = "host"
    except Exception as e:
        print(f"host DSN failed ({e}); docker exec COPY+UPSERT")
        rate = bench_docker(n)
        how = "docker"
    print(f"rows={n} rate={rate:.0f}/s via={how}")
    if rate < 20_000:
        raise SystemExit(f"throughput {rate:.0f} < 20000/s")
    print("bench OK")


if __name__ == "__main__":
    main()
