"""Deterministic correlator: (entity, type, 90s) → Incident. Not an agent."""

from __future__ import annotations

from dataclasses import dataclass, field

from common.contracts import AnomalyEvent, Incident

WINDOW_S = 90.0
_SEV = {"NORMAL": 0.1, "WATCH": 0.3, "WARNING": 0.6, "CRITICAL": 1.0}


@dataclass
class _Bucket:
    entity_id: str
    event_type: str
    t0: float
    events: list[AnomalyEvent] = field(default_factory=list)


class Correlator:
    def __init__(self, window_s: float = WINDOW_S) -> None:
        self.window_s = window_s
        self._open: dict[tuple[str, str], _Bucket] = {}

    def ingest(self, ev: AnomalyEvent, now: float | None = None) -> Incident | None:
        t = now if now is not None else ev.event_time
        key = (ev.entity_id, ev.detector or ev.signal)
        b = self._open.get(key)
        if b is None or t - b.t0 > self.window_s:
            self._open[key] = _Bucket(ev.entity_id, key[1], t, [ev])
            return self._to_incident(self._open[key])
        b.events.append(ev)
        return self._to_incident(b)

    def _to_incident(self, b: _Bucket) -> Incident:
        ev = max(b.events, key=lambda e: _SEV.get(e.severity, 0))
        crit = float((ev.extra or {}).get("entity_criticality", 1.0))
        trend = float((ev.extra or {}).get("trend", 1.0))
        pri = _SEV.get(ev.severity, 0.3) * crit * trend
        return Incident(
            incident_id=f"{b.entity_id}:{b.event_type}:{int(b.t0)}",
            entity_id=b.entity_id,
            event_type=b.event_type,
            severity=ev.severity,
            extra={"priority": pri, "n": len(b.events)},
        )
