"""Data freshness — Track C first-class citizen (FRESH|AGING|STALE|OFFLINE)."""

from __future__ import annotations

from collections import defaultdict, deque
from dataclasses import asdict, dataclass
from typing import Any

from common.devices import DeviceRegistry

LEVELS = ("FRESH", "AGING", "STALE", "OFFLINE")
GAP_MAXLEN = 100
MIN_GAPS_FOR_LEARNED = 5
MAX_GAP_S = 3600.0


@dataclass(slots=True)
class Freshness:
    age_s: float
    level: str
    last_seen: float
    expected_interval_s: float

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def classify(age_s: float, expected_interval_s: float) -> str:
    interval = expected_interval_s if expected_interval_s > 0 else 1.0
    if age_s <= 3 * interval:
        return "FRESH"
    if age_s <= 10 * interval:
        return "AGING"
    if age_s <= 60 * interval:
        return "STALE"
    return "OFFLINE"


def _median(values: list[float]) -> float:
    s = sorted(values)
    n = len(s)
    mid = n // 2
    if n % 2:
        return s[mid]
    return (s[mid - 1] + s[mid]) / 2.0


class IntervalTracker:
    """Learn expected_interval_s as median of the last 100 inter-arrival gaps."""

    def __init__(
        self,
        *,
        registry: DeviceRegistry | None = None,
        maxlen: int = GAP_MAXLEN,
        default_interval_s: float = 1.0,
    ) -> None:
        self.registry = registry or DeviceRegistry({})
        self.maxlen = maxlen
        self.default_interval_s = default_interval_s
        self._gaps: dict[str, deque[float]] = defaultdict(lambda: deque(maxlen=maxlen))
        self._last: dict[str, float] = {}

    def observe(self, device_code: str, event_time: float) -> float:
        prev = self._last.get(device_code)
        self._last[device_code] = event_time
        if prev is not None:
            gap = event_time - prev
            if 0 < gap < MAX_GAP_S:
                self._gaps[device_code].append(gap)
        return self.expected_interval_s(device_code)

    def expected_interval_s(self, device_code: str) -> float:
        gaps = self._gaps.get(device_code)
        if gaps and len(gaps) >= MIN_GAPS_FOR_LEARNED:
            return _median(list(gaps))
        return self.registry.expected_interval_s(device_code, self.default_interval_s)

    def last_seen(self, device_code: str) -> float | None:
        return self._last.get(device_code)

    def freshness(self, device_code: str, now: float) -> Freshness:
        interval = self.expected_interval_s(device_code)
        last = self._last.get(device_code)
        if last is None:
            return Freshness(
                age_s=float("inf"),
                level="OFFLINE",
                last_seen=0.0,
                expected_interval_s=interval,
            )
        age = max(0.0, now - last)
        return Freshness(
            age_s=age,
            level=classify(age, interval),
            last_seen=last,
            expected_interval_s=interval,
        )

    def snapshot(self, now: float) -> dict[str, Freshness]:
        codes = set(self.registry.devices) | set(self._last)
        return {c: self.freshness(c, now) for c in sorted(codes)}
