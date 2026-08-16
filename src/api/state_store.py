"""Redis HASH state:{entity} + in-memory fallback. Demo ticker. No Kafka."""

from __future__ import annotations

import json
import logging
import os
import time
from pathlib import Path
from typing import Any

import yaml

log = logging.getLogger("api.state")
ROOT = Path(__file__).resolve().parents[2]
UI_PATH = ROOT / "domain_pack" / "ui.yaml"

STATES: dict[str, dict[str, Any]] = {}
_redis = None
_redis_failed = False

ALERT_CH = "seal:alerts"
DECISION_CH = "seal:decisions"


def _r():
    global _redis, _redis_failed
    if _redis_failed:
        return None
    if _redis is not None:
        return _redis
    try:
        import redis as redis_lib

        url = os.environ.get("REDIS_URL", "redis://localhost:6379/0")
        _redis = redis_lib.Redis.from_url(url, decode_responses=True)
        _redis.ping()
        return _redis
    except Exception as e:
        log.warning("redis unavailable, memory state: %s", e)
        _redis_failed = True
        _redis = None
        return None


def load_ui() -> dict[str, Any]:
    with open(UI_PATH, encoding="utf-8") as f:
        return yaml.safe_load(f) or {}


def entity_ids() -> list[str]:
    ui = load_ui()
    return [str(e["id"]) for e in (ui.get("entities") or [])]


def write_state(entity_id: str, fields: dict[str, Any]) -> None:
    prev = STATES.get(entity_id) or {}
    row = {**prev, **fields, "entity_id": entity_id, "ts": fields.get("ts", time.time())}
    STATES[entity_id] = row
    r = _r()
    if r is None:
        return
    mapping = {k: json.dumps(v) if not isinstance(v, str) else v for k, v in row.items()}
    try:
        key = f"state:{entity_id}"
        r.hset(key, mapping=mapping)
        r.expire(key, 3600)
    except Exception as e:
        log.warning("redis hset failed: %s", e)


def read_state(entity_id: str) -> dict[str, Any]:
    r = _r()
    if r is not None:
        try:
            raw = r.hgetall(f"state:{entity_id}")
            if raw:
                out = {}
                for k, v in raw.items():
                    try:
                        out[k] = json.loads(v)
                    except Exception:
                        out[k] = v
                return out
        except Exception as e:
            log.debug("redis hgetall skipped: %s", e)
    return dict(STATES.get(entity_id) or {"entity_id": entity_id, "offline": True})


def snapshot(ids: list[str] | None = None) -> dict[str, dict[str, Any]]:
    want = ids if ids is not None else list(STATES) or entity_ids()
    return {i: read_state(i) for i in want}


def publish(channel: str, payload: dict[str, Any]) -> None:
    r = _r()
    if r is None:
        return
    try:
        r.publish(channel, json.dumps(payload))
    except Exception as e:
        log.warning("publish failed: %s", e)


def seed_and_tick() -> None:
    from common.entity_state import has_live_state

    if has_live_state():
        return
    ui = load_ui()
    t = time.time()
    for i, e in enumerate(ui.get("entities") or []):
        eid = str(e["id"])
        prev = STATES.get(eid) or {}
        phase = int(t) % 30
        write_state(
            eid,
            {
                "lat": e.get("lat"),
                "lon": e.get("lon"),
                "name": e.get("name"),
                "value": float(prev.get("value") or 30.0) + ((-1) ** i) * 0.05,
                "quality": 0.98,
                "severity": "WATCH" if phase < 25 else "WARNING",
                "offline": False,
                "ts": t,
            },
        )


def try_refresh_from_pg() -> None:
    dsn = os.environ.get("PG_DSN", "postgresql://seal:seal@localhost:5432/seal")
    try:
        import psycopg

        with psycopg.connect(dsn, connect_timeout=2) as conn:
            rows = conn.execute(
                """
                SELECT DISTINCT ON (entity_id) entity_id, mean_v, quality_ratio, ts
                FROM agg ORDER BY entity_id, ts DESC LIMIT 50
                """
            ).fetchall()
        for entity_id, mean_v, q, ts in rows:
            write_state(
                str(entity_id),
                {
                    "value": float(mean_v or 0),
                    "quality": float(q or 0),
                    "offline": False,
                    "ts": ts.timestamp() if hasattr(ts, "timestamp") else time.time(),
                },
            )
    except Exception as e:
        log.debug("pg refresh skipped: %s", e)
