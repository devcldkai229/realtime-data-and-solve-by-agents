"""Deterministic DQ: PSI, KS, CUSUM, schema diff. Escalate gate for AG-4."""

from __future__ import annotations

from typing import Any

import numpy as np
from scipy import stats


def psi(expected: np.ndarray, actual: np.ndarray, bins: int = 10) -> float:
    e = np.asarray(expected, dtype=float)
    a = np.asarray(actual, dtype=float)
    if e.size == 0 or a.size == 0:
        return 0.0
    lo = min(float(e.min()), float(a.min()))
    hi = max(float(e.max()), float(a.max()))
    if hi <= lo:
        return 0.0
    edges = np.linspace(lo, hi, bins + 1)
    pe, _ = np.histogram(e, bins=edges)
    pa, _ = np.histogram(a, bins=edges)
    pe = pe.astype(float) + 1e-6
    pa = pa.astype(float) + 1e-6
    pe /= pe.sum()
    pa /= pa.sum()
    return float(np.sum((pa - pe) * np.log(pa / pe)))


def ks_test(expected: np.ndarray, actual: np.ndarray) -> float:
    if len(expected) < 2 or len(actual) < 2:
        return 0.0
    return float(stats.ks_2samp(expected, actual).statistic)


def cusum(values: np.ndarray, drift: float = 0.5, threshold: float = 5.0) -> dict[str, Any]:
    x = np.asarray(values, dtype=float)
    if x.size == 0:
        return {"alarm": False, "s_pos": 0.0, "s_neg": 0.0}
    mu = float(np.mean(x[: max(1, len(x) // 3)]))
    sp = sn = 0.0
    alarm = False
    for v in x:
        sp = max(0.0, sp + (v - mu - drift))
        sn = max(0.0, sn + (mu - v - drift))
        if sp > threshold or sn > threshold:
            alarm = True
    return {"alarm": alarm, "s_pos": sp, "s_neg": sn}


def schema_diff(old: dict[str, Any], new: dict[str, Any]) -> list[str]:
    added = [k for k in new if k not in old]
    return added


def should_escalate(
    *,
    n_entities: int = 0,
    new_fields: list[str] | None = None,
    psi_value: float = 0.0,
    psi_duration_min: float = 0.0,
    unknown_pattern: bool = False,
) -> bool:
    if n_entities >= 3:
        return True
    if new_fields:
        return True
    if psi_value > 0.25 and psi_duration_min > 10:
        return True
    if unknown_pattern:
        return True
    return False


def evaluate(expected: np.ndarray, actual: np.ndarray, **meta: Any) -> dict[str, Any]:
    p = psi(expected, actual)
    k = ks_test(expected, actual)
    c = cusum(actual)
    return {
        "type": "DQ_EVENT",
        "psi": p,
        "ks": k,
        "cusum": c,
        "escalate": should_escalate(
            n_entities=int(meta.get("n_entities", 0)),
            new_fields=list(meta.get("new_fields") or []),
            psi_value=p,
            psi_duration_min=float(meta.get("psi_duration_min", 0)),
            unknown_pattern=bool(meta.get("unknown_pattern", False)),
        ),
    }
