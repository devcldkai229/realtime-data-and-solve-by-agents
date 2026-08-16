"""Redis checkpoint for stream-worker partition state (§4.3 / Why 10)."""

from __future__ import annotations

import json
import logging
import os
from typing import Any

log = logging.getLogger(__name__)

TTL_S = 3600
KEY_PREFIX = "ckpt:part:"


class CheckpointStore:
    def __init__(self, redis: Any | None = None) -> None:
        self.redis = redis
        self._mem: dict[str, str] = {}

    @classmethod
    def from_url(cls, url: str | None = None) -> CheckpointStore:
        url = url or os.environ.get("REDIS_URL", "redis://localhost:6379/0")
        try:
            import redis as redis_lib

            client = redis_lib.Redis.from_url(url, decode_responses=True)
            client.ping()
            return cls(client)
        except Exception as e:
            log.warning("redis unavailable, in-memory checkpoint: %s", e)
            return cls(None)

    def _key(self, part: int) -> str:
        return f"{KEY_PREFIX}{part}"

    def save(self, part: int, state: dict[str, Any]) -> None:
        raw = json.dumps(state)
        key = self._key(part)
        self._mem[key] = raw
        if self.redis is None:
            return
        try:
            pipe = self.redis.pipeline()
            pipe.setex(key, TTL_S, raw)
            pipe.execute()
        except Exception as e:
            log.warning("checkpoint save failed: %s", e)

    def restore(self, part: int) -> dict[str, Any] | None:
        key = self._key(part)
        raw = None
        if self.redis is not None:
            try:
                raw = self.redis.get(key)
            except Exception as e:
                log.warning("checkpoint restore failed: %s", e)
        if not raw:
            raw = self._mem.get(key)
        if not raw:
            return None
        if isinstance(raw, bytes):
            raw = raw.decode()
        return json.loads(raw)
