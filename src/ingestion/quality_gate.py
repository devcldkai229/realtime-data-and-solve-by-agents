"""DQ gate — flag and continue; missing device/metrics → DLQ; dup → drop."""

from __future__ import annotations

import logging
from collections import defaultdict, deque
from typing import Any, Literal

from common.contracts import Record
from common.quality import BLOCKING_FLAGS

log = logging.getLogger(__name__)

Action = Literal["ok", "dlq", "drop"]

DEFAULT_BOUNDS: dict[str, tuple[float, float]] = {}
MAX_FUTURE_S = 60.0
MAX_PAST_S = 86_400.0


def sanitize_event_time(event_time: float, now: float) -> tuple[float, list[str]]:
    """Clamp event_time before it can poison watermarks. Returns (et, flags)."""
    flags: list[str] = []
    if event_time > now + MAX_FUTURE_S:
        flags.append("EVENT_TIME_IN_FUTURE")
        return now, flags
    if event_time < now - MAX_PAST_S:
        flags.append("EVENT_TIME_TOO_OLD")
        return now, flags
    return event_time, flags


class QualityGate:
    def __init__(
        self,
        *,
        bounds: dict[str, tuple[float, float]] | None = None,
        stuck_n: int = 8,
        max_rate: dict[str, float] | None = None,
        clock_skew_s: float = 30.0,
        redis: Any | None = None,
        cross_rules: list[dict[str, Any]] | None = None,
        dedup_ttl_s: int = 300,
    ) -> None:
        self.bounds = bounds or dict(DEFAULT_BOUNDS)
        self.stuck_n = stuck_n
        self.max_rate = max_rate or {}
        self.clock_skew_s = clock_skew_s
        self.redis = redis
        self.cross_rules = cross_rules or []
        self.dedup_ttl_s = dedup_ttl_s
        self.dedup_dropped = 0
        self._hist: dict[tuple[str, str], deque[float]] = defaultdict(lambda: deque(maxlen=stuck_n))
        self._last: dict[tuple[str, str], tuple[float, float]] = {}
        self._seq: dict[str, int] = {}
        self._local_dedup: set[str] = set()

    def check(self, rec: Record, *, msg_id: str | None = None) -> tuple[Record, Action, str | None]:
        flags = list(rec.quality.flags)

        if not rec.entity_id or all(v is None for v in rec.signals.values()) or not rec.signals:
            rec.quality.flags = flags
            rec.quality.valid = False
            reason = "missing_entity_id" if not rec.entity_id else "all_signals_null"
            return rec, "dlq", reason

        if msg_id:
            if self._is_dup(msg_id):
                self.dedup_dropped += 1
                return rec, "drop", "duplicate"
            self._mark_seen(msg_id)

        for name, val in rec.signals.items():
            lo_hi = self.bounds.get(f"{rec.entity_id}:{name}") or self.bounds.get(name)
            if lo_hi and not (lo_hi[0] <= val <= lo_hi[1]):
                flags.append("OUT_OF_RANGE")
                break

        for name, val in rec.signals.items():
            key = (rec.entity_id, name)
            buf = self._hist[key]
            buf.append(val)
            if len(buf) >= self.stuck_n:
                mean = sum(buf) / len(buf)
                var = sum((x - mean) ** 2 for x in buf) / len(buf)
                if var == 0.0:
                    flags.append("STUCK_AT")
                    break

        for name, val in rec.signals.items():
            max_r = self.max_rate.get(name)
            if max_r is None:
                continue
            key = (rec.entity_id, name)
            prev = self._last.get(key)
            self._last[key] = (rec.event_time, val)
            if prev is None:
                continue
            dt = rec.event_time - prev[0]
            if dt <= 0:
                continue
            if abs(val - prev[1]) / dt > max_r:
                flags.append("IMPOSSIBLE_RATE")
                break

        if rec.seq is not None:
            prev_seq = self._seq.get(rec.entity_id)
            if prev_seq is not None and rec.seq > prev_seq + 1:
                flags.append("SEQ_GAP")
            self._seq[rec.entity_id] = rec.seq

        skew = rec.ingestion_ts - rec.event_time
        rec.quality.clock_skew_s = skew
        if abs(skew) > self.clock_skew_s:
            flags.append("CLOCK_SKEW")

        rec.event_time, et_flags = sanitize_event_time(rec.event_time, rec.ingestion_ts)
        flags.extend(et_flags)

        for rule in self.cross_rules:
            if self._cross_hit(rec, rule):
                flags.append("CROSS_SIGNAL_CONFLICT")
                break

        rec.quality.flags = list(dict.fromkeys(flags))
        rec.quality.valid = not bool(set(rec.quality.flags) & BLOCKING_FLAGS)
        return rec, "ok", None

    def _is_dup(self, msg_id: str) -> bool:
        if self.redis is not None:
            try:
                ok = self.redis.set(f"dedup:{msg_id}", "1", nx=True, ex=self.dedup_ttl_s)
                return not bool(ok)
            except Exception as e:
                log.debug("redis dedup skipped: %s", e)
        if msg_id in self._local_dedup:
            return True
        return False

    def _mark_seen(self, msg_id: str) -> None:
        if self.redis is None:
            self._local_dedup.add(msg_id)

    def _cross_hit(self, rec: Record, rule: dict[str, Any]) -> bool:
        a = rec.signals.get(rule.get("a", ""))
        b = rec.signals.get(rule.get("b", ""))
        if a is None or b is None:
            return False
        op = rule.get("op", "gt")
        if op == "gt":
            return a > rule.get("a_min", 0) and b > rule.get("b_min", 0)
        if op == "both_high":
            return a >= rule.get("a_min", 0) and b >= rule.get("b_min", 0)
        return False
