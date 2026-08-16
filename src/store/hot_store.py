"""Redis hot store for Track C device state, series, derived, idempotency."""

from __future__ import annotations

import json
import logging
import os
from collections import defaultdict, deque
from dataclasses import dataclass, field
from typing import Any

log = logging.getLogger(__name__)

STATE_TTL = 3600
DERIVED_TTL = 3600
IDEM_TTL = 86400
CACHE_TTL = 900
SERIES_MAXLEN = 600


def _dumps(v: Any) -> str:
    if isinstance(v, str):
        return v
    return json.dumps(v)


def _loads(v: Any) -> Any:
    if v is None:
        return None
    if not isinstance(v, str):
        return v
    try:
        return json.loads(v)
    except (ValueError, TypeError):
        return v


@dataclass
class _MemSeries:
    points: deque[tuple[float, float]] = field(default_factory=lambda: deque(maxlen=SERIES_MAXLEN))


class InMemoryBackend:
    def __init__(self) -> None:
        self.state: dict[str, dict[str, str]] = {}
        self.derived: dict[str, dict[str, str]] = {}
        self.series: dict[tuple[str, str], _MemSeries] = defaultdict(_MemSeries)
        self.idem: dict[str, str] = {}
        self.cache: dict[str, str] = {}

    def set_state(self, code: str, mapping: dict[str, str]) -> None:
        self.state[code] = dict(mapping)

    def get_state(self, code: str) -> dict[str, str]:
        return dict(self.state.get(code) or {})

    def append_series(self, code: str, metric: str, ts: float, value: float) -> None:
        self.series[(code, metric)].points.append((float(ts), float(value)))

    def get_series(self, code: str, metric: str, from_ts: float, to_ts: float) -> list[tuple[float, float]]:
        pts = list(self.series[(code, metric)].points)
        return [(t, v) for t, v in pts if from_ts <= t <= to_ts]

    def all_series_points(self, code: str, metric: str) -> list[tuple[float, float]]:
        return list(self.series[(code, metric)].points)

    def set_derived(self, code: str, mapping: dict[str, str]) -> None:
        self.derived[code] = dict(mapping)

    def get_derived(self, code: str) -> dict[str, str]:
        return dict(self.derived.get(code) or {})

    def set_idem(self, key: str, resource_id: str) -> bool:
        if key in self.idem:
            return False
        self.idem[key] = resource_id
        return True

    def get_idem(self, key: str) -> str | None:
        return self.idem.get(key)

    def set_cache(self, sig: str, value: str) -> None:
        self.cache[sig] = value

    def get_cache(self, sig: str) -> str | None:
        return self.cache.get(sig)


class RedisBackend:
    def __init__(self, client: Any) -> None:
        self.r = client

    def set_state(self, code: str, mapping: dict[str, str]) -> None:
        key = f"dev:state:{code}"
        pipe = self.r.pipeline(transaction=False)
        pipe.hset(key, mapping=mapping)
        pipe.expire(key, STATE_TTL)
        pipe.execute()

    def get_state(self, code: str) -> dict[str, str]:
        raw = self.r.hgetall(f"dev:state:{code}") or {}
        return {str(k): str(v) for k, v in raw.items()}

    def append_series(self, code: str, metric: str, ts: float, value: float) -> None:
        key = f"dev:series:{code}:{metric}"
        pipe = self.r.pipeline(transaction=False)
        pipe.xadd(key, {"ts": str(ts), "v": str(value)}, maxlen=SERIES_MAXLEN, approximate=True)
        pipe.execute()

    def get_series(self, code: str, metric: str, from_ts: float, to_ts: float) -> list[tuple[float, float]]:
        key = f"dev:series:{code}:{metric}"
        try:
            rows = self.r.xrange(key, min="-", max="+")
        except Exception as e:
            log.debug("xrange failed: %s", e)
            return []
        out: list[tuple[float, float]] = []
        for _id, fields in rows or []:
            t = float(fields.get("ts") or 0.0)
            if from_ts <= t <= to_ts:
                out.append((t, float(fields.get("v") or 0.0)))
        return out

    def all_series_points(self, code: str, metric: str) -> list[tuple[float, float]]:
        return self.get_series(code, metric, 0.0, 1e18)

    def set_derived(self, code: str, mapping: dict[str, str]) -> None:
        key = f"dev:derived:{code}"
        pipe = self.r.pipeline(transaction=False)
        pipe.hset(key, mapping=mapping)
        pipe.expire(key, DERIVED_TTL)
        pipe.execute()

    def get_derived(self, code: str) -> dict[str, str]:
        raw = self.r.hgetall(f"dev:derived:{code}") or {}
        return {str(k): str(v) for k, v in raw.items()}

    def set_idem(self, key: str, resource_id: str) -> bool:
        rkey = f"idem:{key}"
        pipe = self.r.pipeline(transaction=False)
        pipe.set(rkey, resource_id, nx=True, ex=IDEM_TTL)
        pipe.execute()
        existing = self.r.get(rkey)
        return existing == resource_id or existing is None

    def get_idem(self, key: str) -> str | None:
        v = self.r.get(f"idem:{key}")
        return str(v) if v is not None else None

    def set_cache(self, sig: str, value: str) -> None:
        pipe = self.r.pipeline(transaction=False)
        pipe.set(f"agent:cache:{sig}", value, ex=CACHE_TTL)
        pipe.execute()

    def get_cache(self, sig: str) -> str | None:
        v = self.r.get(f"agent:cache:{sig}")
        return str(v) if v is not None else None


class HotStore:
    def __init__(self, backend: Any | None = None) -> None:
        self.backend = backend if backend is not None else InMemoryBackend()

    @classmethod
    def from_url(cls, url: str | None = None) -> HotStore:
        url = url or os.environ.get("REDIS_URL")
        if not url:
            return cls(InMemoryBackend())
        try:
            import redis as redis_lib

            client = redis_lib.Redis.from_url(url, decode_responses=True)
            client.ping()
            return cls(RedisBackend(client))
        except Exception as e:
            log.warning("Redis unavailable, using in-memory hot store: %s", e)
            return cls(InMemoryBackend())

    def set_state(
        self,
        code: str,
        metrics: dict[str, float],
        ts: float,
        freshness: dict[str, Any] | None = None,
        src_topic: str | None = None,
    ) -> None:
        mapping = {
            "ts": str(ts),
            "metrics": _dumps(metrics),
            "freshness": _dumps(freshness or {}),
        }
        if src_topic:
            mapping["src_topic"] = src_topic
        for k, v in metrics.items():
            mapping[k] = str(float(v))
        self.backend.set_state(code, mapping)

    def get_state(self, code: str) -> dict[str, Any]:
        raw = self.backend.get_state(code)
        if not raw:
            return {}
        metrics = _loads(raw.get("metrics") or "{}")
        if not isinstance(metrics, dict):
            metrics = {k: float(v) for k, v in raw.items() if k not in ("ts", "metrics", "freshness", "src_topic")}
        return {
            "device_code": code,
            "ts": float(raw.get("ts") or 0.0),
            "metrics": {str(k): float(v) for k, v in (metrics or {}).items()},
            "freshness": _loads(raw.get("freshness") or "{}") or {},
            "src_topic": raw.get("src_topic") or "",
        }

    def append_series(self, code: str, metric: str, ts: float, value: float) -> None:
        self.backend.append_series(code, metric, ts, value)

    def get_series(self, code: str, metric: str, from_ts: float, to_ts: float) -> list[tuple[float, float]]:
        return self.backend.get_series(code, metric, from_ts, to_ts)

    def get_at(self, device: str, metric: str, ts: float) -> float | None:
        pts = self.backend.all_series_points(device, metric)
        if not pts:
            st = self.get_state(device)
            m = (st.get("metrics") or {}).get(metric)
            return float(m) if m is not None else None
        best = min(pts, key=lambda p: abs(p[0] - ts))
        return best[1]

    def set_derived(self, code: str, values: dict[str, Any]) -> None:
        mapping = {k: _dumps(v) for k, v in values.items()}
        self.backend.set_derived(code, mapping)

    def get_derived(self, code: str) -> dict[str, Any]:
        raw = self.backend.get_derived(code)
        return {k: _loads(v) for k, v in raw.items()}

    def put_idem(self, key: str, resource_id: str) -> str:
        existing = self.backend.get_idem(key)
        if existing:
            return existing
        self.backend.set_idem(key, resource_id)
        return self.backend.get_idem(key) or resource_id

    def get_idem(self, key: str) -> str | None:
        return self.backend.get_idem(key)

    def set_cache(self, sig: str, value: Any) -> None:
        self.backend.set_cache(sig, _dumps(value))

    def get_cache(self, sig: str) -> Any:
        return _loads(self.backend.get_cache(sig))


_SINGLETON: HotStore | None = None


def get_hot_store() -> HotStore:
    global _SINGLETON
    if _SINGLETON is None:
        _SINGLETON = HotStore.from_url()
    return _SINGLETON
