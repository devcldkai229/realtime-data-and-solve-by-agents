"""Shared scenario helpers."""

from __future__ import annotations

import time
from typing import Any

from store.hot_store import get_hot_store


def seed_device(code: str, metrics: dict[str, float], level: str = "FRESH", age_s: float = 1.0) -> None:
    hot = get_hot_store()
    ts = time.time() - age_s
    hot.set_state(code, metrics, ts, freshness={"age_s": age_s, "level": level})
    for k, v in metrics.items():
        hot.append_series(code, k, ts, float(v))


def seed_motor_degradation() -> None:
    now = time.time()
    hot = get_hot_store()
    for i, vib in enumerate((1.2, 2.0, 2.8, 3.6, 4.2)):
        ts = now - (5 - i) * 30
        hot.append_series("MOTOR_01", "vibration", ts, vib)
        hot.append_series("MOTOR_01", "current", ts, 16 + i)
        hot.append_series("MOTOR_01", "temperature", ts, 60 + i)
    seed_device("MOTOR_01", {"current": 20.0, "vibration": 4.2, "temperature": 64.0})
    seed_device("CONVEYOR_01", {"speed": 1.0, "load": 180.0})
    seed_device("LINE_01", {"voltage": 380.0, "current": 55.0})


def seed_gas_leak() -> None:
    now = time.time()
    hot = get_hot_store()
    for i in range(6):
        ts = now - (5 - i) * 60
        hot.append_series("GAS_01", "gas", ts, 10.0 + i * 8.0)
    seed_device("GAS_01", {"gas": 50.0})
    hot.set_derived("GAS_01", {"gas_rate_of_rise": {"value": 8.0, "unit": "ppm/min", "flags": []}})
    seed_device("PROBE_01", {"temperature": 780.0})
    seed_device("PRESS_01", {"pressure": 6.5})


def seed_line(level: str = "FRESH", age_s: float = 1.0) -> None:
    seed_device("LINE_01", {"voltage": 380.0, "current": 50.0}, level=level, age_s=age_s)


def claim_refs(result: dict[str, Any]) -> list[str]:
    refs = []
    for c in result.get("claims") or []:
        ref = (c.get("evidence") or {}).get("ref")
        if ref:
            refs.append(str(ref))
    return refs
