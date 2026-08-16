"""Unit tests for fast-lane detectors (GĐ 3)."""

from __future__ import annotations

import math

import numpy as np
from scipy import stats

from stream.fastlane import EWMA, Kalman1D, Kalman2D, RobustStats, hampel

SIGMA = 0.1
TRUE = 30.0


def test_kalman1d_converges_to_constant():
    rng = np.random.default_rng(0)
    kf = Kalman1D(q=1e-6, r=SIGMA**2)
    x_est = 0.0
    for _ in range(100):
        z = float(rng.normal(TRUE, SIGMA))
        x_est, _nis = kf.step(z, 1.0)
    assert abs(x_est - TRUE) < 0.05


def test_nis_matches_chi_square_1():
    rng = np.random.default_rng(1)
    kf = Kalman1D(q=1e-6, r=SIGMA**2)
    nis_samples: list[float] = []
    for i in range(800):
        z = float(rng.normal(TRUE, SIGMA))
        _x, nis = kf.step(z, 1.0)
        if i >= 50:
            nis_samples.append(nis)
    result = stats.kstest(nis_samples, "chi2", args=(1,))
    assert result.pvalue > 0.05, f"KS p={result.pvalue}"


def test_kalman_detects_10sigma_step_within_two_samples():
    rng = np.random.default_rng(2)
    kf = Kalman1D(q=1e-6, r=SIGMA**2)
    for _ in range(80):
        kf.step(float(rng.normal(TRUE, SIGMA)), 1.0)
    flagged = False
    for _ in range(2):
        _x, nis = kf.step(TRUE + 10.0 * SIGMA, 1.0)
        if nis > 9.0:
            flagged = True
            break
    assert flagged, "NIS did not exceed 9 within 2 samples after 10σ jump"


def test_ewma_variable_dt_matches_hand_formula():
    tau = 10.0
    ewma = EWMA(tau)
    hand = None
    dts = (0.5, 1.0, 3.0)
    xs = [20.0 + i * 0.1 for i in range(30)]
    for i, x in enumerate(xs):
        dt = dts[i % 3]
        got, _var, _z = ewma.update(x, dt)
        alpha = 1.0 - math.exp(-dt / tau)
        hand = x if hand is None else alpha * x + (1.0 - alpha) * hand
        assert math.isclose(got, hand, rel_tol=1e-12, abs_tol=1e-12)


def test_robust_z_resists_outlier_classical_z_does_not():
    rng = np.random.default_rng(3)
    inliers = rng.normal(10.0, 0.1, size=8).tolist()
    outlier = 10.0 * 1000.0
    data = inliers + [outlier]

    rs = RobustStats(window=len(data))
    last_inlier_rz = 0.0
    outlier_rz = 0.0
    for i, x in enumerate(data):
        _med, _mad, rz = rs.update(x)
        if i < len(inliers):
            last_inlier_rz = rz
        else:
            outlier_rz = rz

    mean = float(np.mean(data))
    std = float(np.std(data, ddof=1))
    classical_outlier_z = (outlier - mean) / std
    classical_inlier_z = (inliers[-1] - mean) / std

    assert abs(last_inlier_rz) < 3.0
    assert abs(outlier_rz) > 10.0
    assert abs(classical_outlier_z) < 3.0
    assert abs(classical_inlier_z) < 3.0


def test_hampel_replaces_outlier_keeps_inlier():
    median = 10.0
    mad = 0.1
    is_out, cleaned = hampel(1000.0, median, mad, k=3)
    assert is_out is True
    assert cleaned == median
    is_out, cleaned = hampel(10.05, median, mad, k=3)
    assert is_out is False
    assert cleaned == 10.05


def test_kalman2d_forecast_coverage_at_1800s():
    rng = np.random.default_rng(4)
    horizon = 1800.0
    hits = 0
    n = 1000
    for _ in range(n):
        v = float(rng.uniform(-0.02, 0.02))
        p0 = float(rng.normal(20.0, 1.0))
        kf = Kalman2D(q=1e-8, r=0.01)
        t = 0.0
        for _step in range(60):
            t += 1.0
            z = p0 + v * t + float(rng.normal(0.0, 0.1))
            kf.step(z, 1.0)
        point, var = kf.predict(horizon)
        true = p0 + v * (t + horizon)
        half = 1.96 * math.sqrt(max(var, 0.0))
        if abs(true - point) <= half:
            hits += 1
    rate = hits / n
    assert rate >= 0.90, f"coverage {rate:.3f} < 0.90"
