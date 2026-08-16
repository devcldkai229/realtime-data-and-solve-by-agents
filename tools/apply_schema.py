#!/usr/bin/env python3
"""Apply sql/001–004 against PG_DSN, or docker exec if host port is shadowed."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SQL_DIR = ROOT / "sql"
FILES = [
    "001_schema.sql",
    "002_compression.sql",
    "003_caggs.sql",
    "004_retention.sql",
]
DEFAULT_DSN = os.environ.get("PG_DSN", "postgresql://seal:seal@localhost:5432/seal")
CONTAINER = os.environ.get("TIMESCALE_CONTAINER", "khtn-timescaledb-1")


def apply_docker() -> None:
    subprocess.run(["docker", "cp", str(SQL_DIR), f"{CONTAINER}:/tmp/sql"], check=True)
    for name in FILES:
        subprocess.run(
            [
                "docker",
                "exec",
                CONTAINER,
                "psql",
                "-U",
                "seal",
                "-d",
                "seal",
                "-v",
                "ON_ERROR_STOP=1",
                "-f",
                f"/tmp/sql/{name}",
            ],
            check=True,
        )
        print(f"applied {name} (docker)")


def apply(dsn: str = DEFAULT_DSN) -> None:
    try:
        import psycopg

        texts = [(name, (SQL_DIR / name).read_text(encoding="utf-8")) for name in FILES]
        with psycopg.connect(dsn, autocommit=True, connect_timeout=3) as conn:
            with conn.cursor() as cur:
                for name, sql in texts:
                    cur.execute(sql)
                    print(f"applied {name}")
        return
    except Exception as e:
        print(f"host DSN failed ({e}); falling back to docker exec")
        apply_docker()


def main() -> None:
    apply()
    print("schema OK")


if __name__ == "__main__":
    main()
