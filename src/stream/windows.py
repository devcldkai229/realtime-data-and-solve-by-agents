"""Event-time panes, watermark, late data, idle timeout (§4.3 / Why 9).

Clock: every timestamp is a parameter. ``tick(now)`` never reads the wall clock.
Watermark for *closing* is per-entity so one key cannot freeze or close another.
The public ``watermark`` follows ``max(event_time) - delta``, and is advanced
by processing time on idle so silent sources still close windows.

Complexity: O(panes_per_entity) per event for close/evict scans (bounded by
allowed_lateness / pane_size). Adaptive delta is O(buffer) every 1000 samples.
"""

from __future__ import annotations

import math
from collections import deque
from typing import Any, Callable, Iterable, Mapping

import numpy as np

from stream.aggregates import PaneState

ENTITY_TTL_S = 3600.0
DELAY_BUFFER = 10_000
DELTA_MIN = 1.0
DELTA_MAX = 30.0
ADAPT_EVERY = 1000
MAX_FUTURE_S = 60.0

OnClose = Callable[[str, float, PaneState, bool], None]
OnLate = Callable[[str, float, dict], None]


def _pane_start(event_time: float, pane_size_s: float) -> float:
    return math.floor(event_time / pane_size_s) * pane_size_s


def _quality_flags(quality: Any) -> Iterable[str] | None:
    if quality is None:
        return None
    if isinstance(quality, (list, tuple, set)):
        return quality
    flags = getattr(quality, "flags", None)
    if flags is not None:
        return flags
    return None


class WindowManager:
    """Keyed tumbling panes with adaptive watermark and allowed lateness."""

    __slots__ = (
        "pane_size_s",
        "delta",
        "allowed_lateness_s",
        "idle_timeout_s",
        "adaptive_delta",
        "panes",
        "on_close",
        "on_late",
        "windows_closed",
        "late_events",
        "watermark_idle_advances",
        "watermark_jumps_rejected",
        "entities_evicted",
        "_watermark",
        "_max_et_global",
        "_entity_max_et",
        "_entity_wm",
        "_closed",
        "_last_ingestion",
        "_last_ingest_global",
        "_delays",
        "_n_samples",
    )

    def __init__(
        self,
        pane_size_s: float = 60,
        delta_s: float = 5.0,
        allowed_lateness_s: float = 120,
        idle_timeout_s: float = 30,
        adaptive_delta: bool = True,
    ) -> None:
        self.pane_size_s = float(pane_size_s)
        self.delta = float(delta_s)
        self.allowed_lateness_s = float(allowed_lateness_s)
        self.idle_timeout_s = float(idle_timeout_s)
        self.adaptive_delta = adaptive_delta
        self.panes: dict[str, dict[float, PaneState]] = {}
        self.on_close: OnClose = self._noop_close
        self.on_late: OnLate = self._noop_late
        self.windows_closed = 0
        self.late_events = 0
        self.watermark_idle_advances = 0
        self.watermark_jumps_rejected = 0
        self.entities_evicted = 0
        self._watermark = float("-inf")
        self._max_et_global = float("-inf")
        self._entity_max_et: dict[str, float] = {}
        self._entity_wm: dict[str, float] = {}
        self._closed: dict[str, set[float]] = {}
        self._last_ingestion: dict[str, float] = {}
        self._last_ingest_global: float | None = None
        self._delays: deque[float] = deque(maxlen=DELAY_BUFFER)
        self._n_samples = 0

    @staticmethod
    def _noop_close(entity_id: str, window_end: float, pane: PaneState, corrected: bool) -> None:
        return None

    @staticmethod
    def _noop_late(entity_id: str, event_time: float, payload: dict) -> None:
        return None

    @property
    def watermark(self) -> float:
        return self._watermark

    def on_event(
        self,
        entity_id: str,
        event_time: float,
        ingestion_ts: float,
        signals: Mapping[str, float],
        quality: Any,
    ) -> None:
        self._last_ingest_global = ingestion_ts
        self._last_ingestion[entity_id] = ingestion_ts
        self._n_samples += 1
        self._delays.append(ingestion_ts - event_time)
        if self.adaptive_delta and self._n_samples % ADAPT_EVERY == 0:
            self._refresh_delta()

        if event_time > ingestion_ts + MAX_FUTURE_S:
            self.watermark_jumps_rejected += 1
            self.late_events += 1
            self.on_late(
                entity_id,
                event_time,
                {"signals": dict(signals), "ingestion_ts": ingestion_ts, "reason": "future_jump"},
            )
            return

        self._max_et_global = max(self._max_et_global, event_time)
        prev_max = self._entity_max_et.get(entity_id, float("-inf"))
        self._entity_max_et[entity_id] = max(prev_max, event_time)

        self._watermark = max(self._watermark, self._max_et_global - self.delta)
        ent_wm = max(self._entity_wm.get(entity_id, float("-inf")), self._entity_max_et[entity_id] - self.delta)
        self._entity_wm[entity_id] = ent_wm

        start = _pane_start(event_time, self.pane_size_s)
        window_end = start + self.pane_size_s

        if ent_wm > window_end + self.allowed_lateness_s:
            self.late_events += 1
            self.on_late(
                entity_id,
                event_time,
                {"signals": dict(signals), "ingestion_ts": ingestion_ts, "pane_start": start},
            )
            self._close_and_evict(entity_id)
            return

        entity_panes = self.panes.setdefault(entity_id, {})
        pane = entity_panes.get(start)
        if pane is None:
            pane = PaneState.empty()
            entity_panes[start] = pane
        pane.add(event_time, signals, quality_flags=_quality_flags(quality))

        closed = self._closed.setdefault(entity_id, set())
        if start in closed:
            self.on_close(entity_id, window_end, pane, True)
        self._close_and_evict(entity_id)

    def tick(self, now: float) -> None:
        if (
            self._last_ingest_global is not None
            and now - self._last_ingest_global >= self.idle_timeout_s
        ):
            idle_w = now - self.delta
            self._watermark = max(self._watermark, idle_w)
            self.watermark_idle_advances += 1
            for eid in list(self.panes):
                self._entity_wm[eid] = max(self._entity_wm.get(eid, float("-inf")), idle_w)
                self._close_and_evict(eid)

        stale = [
            eid
            for eid, ts in self._last_ingestion.items()
            if now - ts > ENTITY_TTL_S
        ]
        for eid in stale:
            self.panes.pop(eid, None)
            self._closed.pop(eid, None)
            self._entity_max_et.pop(eid, None)
            self._entity_wm.pop(eid, None)
            self._last_ingestion.pop(eid, None)
            self.entities_evicted += 1

    def sliding(self, entity_id: str, n_panes: int = 5) -> PaneState:
        entity_panes = self.panes.get(entity_id) or {}
        if not entity_panes:
            return PaneState.empty()
        starts = sorted(entity_panes)[-n_panes:]
        acc = PaneState.empty()
        for start in starts:
            acc = acc.merge(entity_panes[start])
        return acc

    def _refresh_delta(self) -> None:
        if not self._delays:
            return
        p99 = float(np.percentile(np.fromiter(self._delays, dtype=np.float64), 99))
        self.delta = min(DELTA_MAX, max(DELTA_MIN, p99))

    def _close_and_evict(self, entity_id: str) -> None:
        entity_panes = self.panes.get(entity_id)
        if not entity_panes:
            return
        ent_wm = self._entity_wm.get(entity_id, float("-inf"))
        closed = self._closed.setdefault(entity_id, set())
        drop: list[float] = []
        for start, pane in list(entity_panes.items()):
            window_end = start + self.pane_size_s
            if start not in closed and window_end <= ent_wm:
                closed.add(start)
                self.windows_closed += 1
                self.on_close(entity_id, window_end, pane, False)
            if ent_wm > window_end + self.allowed_lateness_s:
                drop.append(start)
        for start in drop:
            entity_panes.pop(start, None)
            closed.discard(start)
        if not entity_panes:
            self.panes.pop(entity_id, None)

    def dump(self) -> dict[str, Any]:
        return {
            "delta": self.delta,
            "watermark": self._watermark,
            "max_et_global": self._max_et_global,
            "entity_max_et": dict(self._entity_max_et),
            "entity_wm": dict(self._entity_wm),
            "closed": {k: list(v) for k, v in self._closed.items()},
            "last_ingestion": dict(self._last_ingestion),
            "last_ingest_global": self._last_ingest_global,
            "n_samples": self._n_samples,
            "panes": {
                eid: {str(st): pane.dump() for st, pane in by.items()}
                for eid, by in self.panes.items()
            },
        }

    def load(self, d: dict[str, Any]) -> None:
        self.delta = float(d.get("delta", self.delta))
        self._watermark = float(d.get("watermark", float("-inf")))
        self._max_et_global = float(d.get("max_et_global", float("-inf")))
        self._entity_max_et = {k: float(v) for k, v in (d.get("entity_max_et") or {}).items()}
        self._entity_wm = {k: float(v) for k, v in (d.get("entity_wm") or {}).items()}
        self._closed = {k: set(v) for k, v in (d.get("closed") or {}).items()}
        self._last_ingestion = {k: float(v) for k, v in (d.get("last_ingestion") or {}).items()}
        lig = d.get("last_ingest_global")
        self._last_ingest_global = float(lig) if lig is not None else None
        self._n_samples = int(d.get("n_samples") or 0)
        self.panes = {}
        for eid, by in (d.get("panes") or {}).items():
            self.panes[eid] = {float(st): PaneState.load(p) for st, p in by.items()}
