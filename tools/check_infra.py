#!/usr/bin/env python3
"""Doctor: Compose infra + Kafka/Redis/PG/EMQX. App processes optional."""

from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import urllib.request

WANTED = ("redpanda", "redis", "timescaledb", "emqx", "rp-connect")


def _ok(name: str, ok: bool, detail: str = "") -> bool:
    mark = "OK" if ok else "FAIL"
    print(f"[{mark}] {name}" + (f" — {detail}" if detail else ""))
    return ok


def compose_ps() -> dict[str, str]:
    try:
        raw = subprocess.check_output(
            ["docker", "compose", "ps", "--format", "json"],
            stderr=subprocess.DEVNULL,
            text=True,
            timeout=20,
        )
    except Exception as e:
        print(f"[FAIL] docker compose ps — {e}")
        return {}
    out: dict[str, str] = {}
    raw = raw.strip()
    if not raw:
        return out
    # compose may emit NDJSON or a JSON array
    try:
        data = json.loads(raw)
        rows = data if isinstance(data, list) else [data]
    except json.JSONDecodeError:
        rows = []
        for line in raw.splitlines():
            try:
                rows.append(json.loads(line))
            except json.JSONDecodeError:
                continue
    for row in rows:
        svc = str(row.get("Service") or "")
        st = str(row.get("Health") or row.get("State") or "")
        out[svc] = st
    return out


def kafka_parts() -> tuple[bool, str]:
    try:
        from confluent_kafka.admin import AdminClient

        a = AdminClient({"bootstrap.servers": os.environ.get("KAFKA_BOOTSTRAP", "localhost:19092")})
        md = a.list_topics(timeout=8)
        raw = md.topics.get("iot.raw")
        ing = md.topics.get("iot.ingress")
        nraw = len(raw.partitions) if raw else 0
        ning = len(ing.partitions) if ing else 0
        return nraw == 24 and ning == 24, f"iot.raw={nraw} iot.ingress={ning} topics={len(md.topics)}"
    except Exception as e:
        return False, str(e)


def redis_ping() -> tuple[bool, str]:
    try:
        import redis

        r = redis.Redis.from_url(os.environ.get("REDIS_URL", "redis://localhost:6379/0"))
        return bool(r.ping()), "PONG"
    except Exception as e:
        return False, str(e)


def pg_ok() -> tuple[bool, str]:
    dsn = os.environ.get("PG_DSN", "postgresql://seal:seal@localhost:5432/seal")
    try:
        import psycopg

        with psycopg.connect(dsn, connect_timeout=2) as c:
            c.execute("SELECT 1")
        return True, "SELECT 1 via DSN"
    except Exception as e:
        try:
            subprocess.check_output(
                [
                    "docker",
                    "exec",
                    "khtn-timescaledb-1",
                    "psql",
                    "-U",
                    "seal",
                    "-d",
                    "seal",
                    "-c",
                    "SELECT 1",
                ],
                stderr=subprocess.STDOUT,
                timeout=10,
            )
            return True, f"host DSN failed; docker exec OK ({e.__class__.__name__})"
        except Exception as e2:
            return False, f"{e}; docker exec: {e2}"


def tcp(host: str, port: int) -> bool:
    s = socket.socket()
    s.settimeout(2)
    try:
        s.connect((host, port))
        return True
    except OSError:
        return False
    finally:
        s.close()


def api_health() -> tuple[bool, str]:
    try:
        with urllib.request.urlopen("http://127.0.0.1:8000/health", timeout=2) as r:
            return r.status == 200, r.read().decode()[:80]
    except Exception as e:
        return False, f"not running ({e.__class__.__name__})"


def main() -> None:
    failed = 0
    ps = compose_ps()
    for svc in WANTED:
        st = (ps.get(svc) or "").lower()
        ok = "healthy" in st or st in ("running", "up")
        if svc == "rp-connect":
            ok = st in ("running", "up") or "healthy" in st
        if not _ok(f"compose:{svc}", ok, ps.get(svc) or "missing"):
            failed += 1
    ok, d = kafka_parts()
    failed += 0 if _ok("kafka", ok, d) else 1
    ok, d = redis_ping()
    failed += 0 if _ok("redis", ok, d) else 1
    ok, d = pg_ok()
    failed += 0 if _ok("postgres", ok, d) else 1
    failed += 0 if _ok("emqx:1883", tcp("127.0.0.1", 1883)) else 1
    ok, d = api_health()
    _ok("api /health", ok, d)  # warn only
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
