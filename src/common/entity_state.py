"""Redis HASH state:{entity}. Used by stream-worker and API. No domain signal names."""

from __future__ import annotations

import json
import logging
import os
import time
from typing import Any

log = logging.getLogger("entity_state")
_redis = None
_failed = False
_last_write: dict[str, float] = {}


def _client():
    global _redis, _failed
    if _failed:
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
        log.warning("redis unavailable: %s", e)
        _failed = True
        return None


def write_entity_state(entity_id: str, fields: dict[str, Any], *, min_interval_s: float = 1.0) -> None:
    now = time.time()
    if now - _last_write.get(entity_id, 0.0) < min_interval_s:
        return
    _last_write[entity_id] = now
    row = {**fields, "entity_id": entity_id, "live": True, "offline": False}
    row.setdefault("ts", now)
    r = _client()
    if r is None:
        return
    mapping = {k: json.dumps(v) if not isinstance(v, str) else v for k, v in row.items()}
    try:
        key = f"state:{entity_id}"
        r.hset(key, mapping=mapping)
        r.expire(key, 3600)
    except Exception as e:
        log.warning("hset failed: %s", e)


def has_live_state() -> bool:
    r = _client()
    if r is None:
        return False
    try:
        return next(r.scan_iter(match="state:*", count=8), None) is not None
    except Exception:
        return False
