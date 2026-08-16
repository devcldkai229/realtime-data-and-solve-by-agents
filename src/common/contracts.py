"""Shared envelopes. Hot-path types use slots; no domain signal names."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any


@dataclass(slots=True)
class RawEnvelope:
    """Bronze: original MQTT bytes. Do not parse payload here."""

    payload: bytes
    source_id: str
    source_meta: dict = field(default_factory=dict)
    ingestion_ts: float = 0.0


@dataclass(slots=True)
class Quality:
    valid: bool = True
    flags: list[str] = field(default_factory=list)
    clock_skew_s: float = 0.0


@dataclass(slots=True)
class Record:
    """Silver envelope (§4.2). Partition key = entity_id from here on."""

    schema_version: int = 1
    entity_id: str = ""
    entity_type: str = ""
    site: str = ""
    event_time: float = 0.0
    ingestion_ts: float = 0.0
    seq: int | None = None
    signals: dict[str, float] = field(default_factory=dict)
    labels: dict[str, str] = field(default_factory=dict)
    quality: Quality = field(default_factory=Quality)
    raw_extra: dict[str, Any] = field(default_factory=dict)
    meta: dict[str, Any] = field(default_factory=dict)

    @property
    def device_code(self) -> str:
        return self.entity_id

    @device_code.setter
    def device_code(self, value: str) -> None:
        self.entity_id = value

    @property
    def metrics(self) -> dict[str, float]:
        return self.signals

    @metrics.setter
    def metrics(self, value: dict[str, float]) -> None:
        self.signals = value

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["device_code"] = self.entity_id
        d["metrics"] = d.get("signals") or {}
        return d

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> Record:
        q = d.get("quality") or {}
        if isinstance(q, Quality):
            quality = q
        else:
            quality = Quality(
                valid=bool(q.get("valid", True)),
                flags=list(q.get("flags") or []),
                clock_skew_s=float(q.get("clock_skew_s") or 0.0),
            )
        signals_src = d.get("signals") or d.get("metrics") or {}
        return cls(
            schema_version=int(d.get("schema_version") or 1),
            entity_id=str(d.get("entity_id") or d.get("device_code") or ""),
            entity_type=str(d.get("entity_type") or d.get("device_type") or ""),
            site=str(d.get("site") or ""),
            event_time=float(d.get("event_time") or 0.0),
            ingestion_ts=float(d.get("ingestion_ts") or 0.0),
            seq=d.get("seq"),
            signals={k: float(v) for k, v in signals_src.items()},
            labels=dict(d.get("labels") or {}),
            quality=quality,
            raw_extra=dict(d.get("raw_extra") or {}),
            meta=dict(d.get("meta") or {}),
        )


@dataclass(slots=True)
class SignalStats:
    n: int = 0
    mean: float = 0.0
    std: float = 0.0
    min: float = 0.0
    max: float = 0.0
    p95: float = 0.0
    slope: float = 0.0
    r2: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(slots=True)
class AggWindow:
    entity_id: str = ""
    window_type: str = "1m"
    start: float = 0.0
    end: float = 0.0
    record_count: int = 0
    quality_ratio: float = 1.0
    stats: dict[str, SignalStats] = field(default_factory=dict)
    derived: dict[str, float] = field(default_factory=dict)
    closed_at: float = 0.0
    corrected: bool = False

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["stats"] = {k: v if isinstance(v, dict) else v.to_dict() for k, v in self.stats.items()}
        return d


@dataclass(slots=True)
class AnomalyEvent:
    entity_id: str = ""
    signal: str = ""
    detector: str = ""
    severity: str = "WATCH"
    score: float = 0.0
    event_time: float = 0.0
    emitted_at: float = 0.0
    extra: dict[str, Any] = field(default_factory=dict)
    scope: str = "ENTITY"

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(slots=True)
class Incident:
    incident_id: str = ""
    entity_id: str = ""
    event_type: str = ""
    severity: str = "WATCH"
    quality_ratio: float = 1.0
    rca_confidence: float = 0.5
    novelty: float = 0.0
    irreversible: bool = False
    entity_criticality: float = 1.0
    trend: float = 1.0
    rain_mmh: float = 0.0
    rca_primary: str = ""
    flags: list[str] = field(default_factory=list)
    extra: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(slots=True)
class AgentMessage:
    schema_version: int = 1
    incident_id: str = ""
    turn: int = 0
    from_agent: str = ""
    to_agent: str = ""
    model: str = ""
    claims: list[dict[str, Any]] = field(default_factory=list)
    proposal: dict[str, Any] = field(default_factory=dict)
    budget_used: dict[str, Any] = field(default_factory=dict)
    flags: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    def validate_claims(self) -> None:
        for c in self.claims:
            ev = c.get("evidence") or {}
            if not ev.get("ref"):
                raise ValueError("claims[].evidence.ref required")


@dataclass(slots=True)
class Decision:
    incident_id: str = ""
    engine: str = ""
    actions: list[dict[str, Any]] = field(default_factory=list)
    extra: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)
