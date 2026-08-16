"""Kalman2D forecast wrapper: point, ci95, p_exceed."""

from __future__ import annotations

import math
from collections.abc import Sequence

from stream.fastlane import Kalman2D

HORIZON_S = 1800.0


def forecast_series(
    values: Sequence[float],
    *,
    dt: float = 1.0,
    horizon_s: float = HORIZON_S,
    threshold: float | None = None,
) -> dict:
    kf = Kalman2D()
    last = 0.0
    for v in values:
        last = float(v)
        kf.step(last, dt)
    mu, var = kf.predict(horizon_s)
    sd = math.sqrt(max(var, 0.0))
    lo, hi = mu - 1.96 * sd, mu + 1.96 * sd
    thr = float(threshold) if threshold is not None else last
    p = kf.p_exceed(thr, horizon_s)
    return {
        "point": mu,
        "ci95": [lo, hi],
        "p_exceed": float(min(1.0, max(0.0, p))),
        "horizon_s": horizon_s,
    }
