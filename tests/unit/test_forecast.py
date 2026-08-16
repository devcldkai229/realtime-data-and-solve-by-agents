"""Kalman2D forecast envelope."""

from __future__ import annotations

from ai.forecast import forecast_series


def test_ci95_contains_point_and_p_exceed_unit_interval():
    r = forecast_series([1.0, 1.1, 1.2, 1.3, 1.4, 1.5], dt=1.0, horizon_s=1800.0, threshold=10.0)
    lo, hi = r["ci95"]
    assert lo < r["point"] < hi
    assert 0.0 <= r["p_exceed"] <= 1.0
