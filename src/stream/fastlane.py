"""Fast-lane detectors: Kalman NIS, EWMA, robust-z, Hampel (§4.3 / Why 5).

O(1) per sample on the hot path. Kalman1D is scalar Python only (no numpy).
NIS ~ χ²(1) when the filter matches the data, so a jump of 10σ is a real
p-value, not a magic threshold.
"""

from __future__ import annotations

import math
from collections import deque
from typing import Sequence

import numpy as np

_MAD_SCALE = 0.6745  # Φ⁻¹(0.75); robust_z = 0.6745 * (x-med) / MAD
_HAMPEL_MAD = 1.0 / _MAD_SCALE  # ≈ 1.4826


class Kalman1D:
    """Scalar random-walk Kalman. Pure Python floats only (no ndarray).

    ``step`` is O(1) time and memory. ``nis = innov² / S`` ~ χ²(1).
    """

    __slots__ = ("q", "r", "x", "P", "_ready")

    def __init__(self, q: float = 1e-6, r: float = 0.01) -> None:
        self.q = q
        self.r = r
        self.x = 0.0
        self.P = 1.0
        self._ready = False

    def step(self, z: float, dt: float) -> tuple[float, float]:
        if not self._ready:
            self.x = z
            self.P = self.r
            self._ready = True
            return self.x, 0.0
        x_pred = self.x
        p_pred = self.P + self.q * dt
        s = p_pred + self.r
        k = p_pred / s
        innov = z - x_pred
        self.x = x_pred + k * innov
        self.P = (1.0 - k) * p_pred
        nis = (innov * innov) / s if s > 0.0 else 0.0
        return self.x, nis


class Kalman2D:
    """Constant-velocity Kalman; state ``[value, velocity]``.

    Process noise is discrete white acceleration (Bar-Shalom).
    """

    __slots__ = ("q", "r", "x", "P", "_ready")

    def __init__(self, q: float = 1e-8, r: float = 0.01) -> None:
        self.q = q
        self.r = r
        self.x = np.zeros(2)
        self.P = np.eye(2)
        self._ready = False

    def _F(self, dt: float) -> np.ndarray:
        return np.array([[1.0, dt], [0.0, 1.0]], dtype=float)

    def _Q(self, dt: float) -> np.ndarray:
        dt2 = dt * dt
        dt3 = dt2 * dt
        return self.q * np.array(
            [[dt3 / 3.0, dt2 / 2.0], [dt2 / 2.0, dt]],
            dtype=float,
        )

    def step(self, z: float, dt: float) -> tuple[float, float]:
        if not self._ready:
            self.x[:] = (z, 0.0)
            self.P = np.diag([self.r, 1.0])
            self._ready = True
            return float(self.x[0]), 0.0
        F = self._F(dt)
        self.x = F @ self.x
        self.P = F @ self.P @ F.T + self._Q(dt)
        h = np.array([1.0, 0.0])
        s = float(h @ self.P @ h + self.r)
        k = (self.P @ h) / s
        innov = z - float(self.x[0])
        self.x = self.x + k * innov
        self.P = self.P - np.outer(k, k) * s
        nis = (innov * innov) / s if s > 0.0 else 0.0
        return float(self.x[0]), nis

    def predict(self, horizon_s: float) -> tuple[float, float]:
        dt = float(horizon_s)
        F = self._F(dt)
        x = F @ self.x
        P = F @ self.P @ F.T + self._Q(dt)
        return float(x[0]), float(P[0, 0])

    def p_exceed(self, threshold: float, horizon_s: float) -> float:
        mu, var = self.predict(horizon_s)
        if var <= 0.0:
            return 1.0 if mu > threshold else 0.0
        z = (threshold - mu) / math.sqrt(var)
        return 0.5 * math.erfc(z / math.sqrt(2.0))


class EWMA:
    """Time-aware EWMA: ``alpha = 1 - exp(-dt / tau)``."""

    __slots__ = ("tau", "ewma", "ewmvar", "_ready")

    def __init__(self, tau: float) -> None:
        self.tau = tau
        self.ewma = 0.0
        self.ewmvar = 0.0
        self._ready = False

    def update(self, x: float, dt: float) -> tuple[float, float, float]:
        if not self._ready:
            self.ewma = x
            self.ewmvar = 0.0
            self._ready = True
            return self.ewma, self.ewmvar, 0.0
        alpha = 1.0 - math.exp(-dt / self.tau)
        prev = self.ewma
        self.ewma = alpha * x + (1.0 - alpha) * prev
        delta = x - prev
        self.ewmvar = (1.0 - alpha) * (self.ewmvar + alpha * delta * delta)
        z = 0.0 if self.ewmvar <= 0.0 else (x - self.ewma) / math.sqrt(self.ewmvar)
        return self.ewma, self.ewmvar, z


class RobustStats:
    """Rolling median / MAD / robust-z. Memory O(window)."""

    __slots__ = ("_window", "_buf")

    def __init__(self, window: int) -> None:
        self._window = window
        self._buf: deque[float] = deque(maxlen=window)

    def update(self, x: float) -> tuple[float, float, float]:
        self._buf.append(x)
        arr: Sequence[float] = list(self._buf)
        med = _median(arr)
        deviations = [abs(v - med) for v in arr]
        mad = _median(deviations)
        if mad == 0.0:
            rz = 0.0 if x == med else float("inf")
        else:
            rz = _MAD_SCALE * (x - med) / mad
        return med, mad, rz


def hampel(x: float, median: float, mad: float, k: float = 3) -> tuple[bool, float]:
    """Replace outliers with the median; leave inliers unchanged."""
    if mad == 0.0:
        if x != median:
            return True, median
        return False, x
    thresh = k * _HAMPEL_MAD * mad
    if abs(x - median) > thresh:
        return True, median
    return False, x


def _median(vals: Sequence[float]) -> float:
    n = len(vals)
    if n == 0:
        return 0.0
    s = sorted(vals)
    mid = n // 2
    if n % 2:
        return s[mid]
    return 0.5 * (s[mid - 1] + s[mid])
