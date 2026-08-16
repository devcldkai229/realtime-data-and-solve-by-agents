"""Adaptive depth L0–L3 (§4.6). Target L0 ≈ 65% on light replay."""

from __future__ import annotations

import random

from common.contracts import Incident
from common.metrics import seal_router_depth_total

_SEV = {"NORMAL": 0.05, "WATCH": 0.12, "WARNING": 0.55, "CRITICAL": 0.88}


def score(inc: Incident) -> float:
    return (
        0.32 * _SEV.get(inc.severity, 0.2)
        + 0.28 * (1.0 if inc.irreversible else 0.0)
        + 0.18 * float(inc.novelty)
        + 0.14 * (1.0 - float(inc.rca_confidence))
        + 0.08 * (1.0 if inc.quality_ratio < 0.8 else 0.0)
    )


def depth_for(inc: Incident) -> str:
    s = score(inc)
    if s < 0.22:
        lvl = "L0"
    elif s < 0.38:
        lvl = "L1"
    elif s < 0.58:
        lvl = "L2"
    else:
        lvl = "L3"
    seal_router_depth_total.labels(level=lvl).inc()
    return lvl


def synthetic_incidents(n: int, seed: int = 11) -> list[Incident]:
    rng = random.Random(seed)
    out: list[Incident] = []
    for i in range(n):
        r = rng.random()
        if r < 0.64:
            sev, nov, rca, irrev, q = "WATCH", rng.uniform(0, 0.08), rng.uniform(0.88, 0.98), False, 1.0
        elif r < 0.84:
            sev, nov, rca, irrev, q = "WARNING", rng.uniform(0.25, 0.45), rng.uniform(0.55, 0.75), False, 0.95
        elif r < 0.96:
            sev, nov, rca, irrev, q = "CRITICAL", rng.uniform(0.45, 0.7), rng.uniform(0.35, 0.6), False, 0.9
        else:
            sev, nov, rca, irrev, q = "CRITICAL", rng.uniform(0.6, 0.9), rng.uniform(0.2, 0.5), True, 0.85
        rain = rng.choice([0.0, 0.0, 0.0, 12.0])
        primary = "rain" if rain > 5 else rng.choice(["heat", "humidity", "rain", "unknown"])
        out.append(
            Incident(
                incident_id=f"inc-{i:04d}",
                entity_id=f"e-{i % 40}",
                event_type="anomaly",
                severity=sev,
                quality_ratio=q,
                rca_confidence=rca,
                novelty=nov,
                irreversible=irrev,
                rain_mmh=rain,
                rca_primary=primary,
            )
        )
    return out


def replay_depths(n: int = 200, seed: int = 11) -> dict[str, int]:
    counts = {"L0": 0, "L1": 0, "L2": 0, "L3": 0}
    for inc in synthetic_incidents(n, seed):
        counts[depth_for(inc)] += 1
    return counts
