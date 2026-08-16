"""Unit tests for streaming aggregates (GĐ 1). Written before implementation."""

from __future__ import annotations

import math

import numpy as np
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from stream.aggregates import PaneState, SignalAcc, SlopeAgg, TDigestAgg, Welford

RTOL = 1e-9
ASSOC_RTOL = 1e-12
RNG = np.random.default_rng(42)


def _welford_from(data: np.ndarray) -> Welford:
    w = Welford.empty()
    for x in data:
        w.add(float(x))
    return w


def _slope_from(t: np.ndarray, v: np.ndarray) -> SlopeAgg:
    s = SlopeAgg.empty()
    for ti, vi in zip(t, v, strict=True):
        s.add(float(ti), float(vi))
    return s


# ---------------------------------------------------------------------------
# 1. Welford.var vs numpy.var(ddof=1)
# ---------------------------------------------------------------------------
def test_welford_var_matches_numpy():
    data = RNG.normal(loc=0.0, scale=1.0, size=10_000)
    w = _welford_from(data)
    expected = float(np.var(data, ddof=1))
    assert w.n == 10_000
    np.testing.assert_allclose(w.var, expected, rtol=RTOL, atol=0.0)


# ---------------------------------------------------------------------------
# 2. Catastrophic cancellation: naive formula fails, Welford does not
# ---------------------------------------------------------------------------
def test_welford_survives_catastrophic_cancellation():
    data = RNG.normal(loc=1010.3, scale=0.1, size=10_000)
    w = _welford_from(data)
    expected = float(np.var(data, ddof=1))
    np.testing.assert_allclose(w.var, expected, rtol=RTOL, atol=0.0)


def test_naive_sum_sq_formula_is_catastrophically_wrong():
    """Prove (Σx² − (Σx)²/n)/(n−1) has relative error > 1e-3 on ~N(1010.3, 0.1).

    numpy.float64 pairwise summation hides the cancellation; the naive
    two-pass formula in float32 (the arithmetic the design doc warns about)
    does not.
    """
    data = RNG.normal(loc=1010.3, scale=0.1, size=10_000)
    true_var = float(np.var(data, ddof=1))
    x32 = data.astype(np.float32)
    n32 = np.float32(x32.size)
    naive = float((np.sum(x32**2) - np.sum(x32) ** 2 / n32) / (n32 - np.float32(1)))
    rel_err = abs(naive - true_var) / true_var
    assert rel_err > 1e-3, f"expected naive relative error > 1e-3, got {rel_err}"


# ---------------------------------------------------------------------------
# 3. Welford.merge(a,b) == Welford on concat
# ---------------------------------------------------------------------------
def test_welford_merge_equals_direct():
    a_data = RNG.normal(size=500)
    b_data = RNG.normal(loc=3.0, scale=2.0, size=700)
    merged = _welford_from(a_data).merge(_welford_from(b_data))
    direct = _welford_from(np.concatenate([a_data, b_data]))
    assert merged.n == direct.n
    np.testing.assert_allclose(merged.mean, direct.mean, rtol=RTOL, atol=0.0)
    np.testing.assert_allclose(merged.var, direct.var, rtol=RTOL, atol=0.0)


# ---------------------------------------------------------------------------
# 4. Associativity
# ---------------------------------------------------------------------------
def test_welford_merge_associative():
    a = _welford_from(RNG.normal(size=80))
    b = _welford_from(RNG.normal(loc=2.0, size=90))
    c = _welford_from(RNG.normal(loc=-1.0, scale=0.5, size=70))
    left = a.merge(b).merge(c)
    right = a.merge(b.merge(c))
    assert left.n == right.n
    np.testing.assert_allclose(left.mean, right.mean, rtol=ASSOC_RTOL, atol=0.0)
    np.testing.assert_allclose(left.var, right.var, rtol=ASSOC_RTOL, atol=0.0)


# ---------------------------------------------------------------------------
# 5. Identity element
# ---------------------------------------------------------------------------
def test_welford_merge_empty_is_identity():
    a = _welford_from(RNG.normal(size=200))
    merged = a.merge(Welford.empty())
    assert merged.n == a.n
    np.testing.assert_allclose(merged.mean, a.mean, rtol=RTOL, atol=0.0)
    np.testing.assert_allclose(merged.var, a.var, rtol=RTOL, atol=0.0)
    np.testing.assert_allclose(merged.std, a.std, rtol=RTOL, atol=0.0)


# ---------------------------------------------------------------------------
# 6. Edge cases
# ---------------------------------------------------------------------------
def test_welford_n0_var_zero_not_nan():
    w = Welford.empty()
    assert w.n == 0
    assert w.var == 0.0
    assert w.std == 0.0
    assert not math.isnan(w.var)
    assert not math.isnan(w.mean)


def test_welford_n1_var_zero():
    w = Welford.empty()
    w.add(42.0)
    assert w.n == 1
    assert w.mean == 42.0
    assert w.var == 0.0
    assert w.std == 0.0


def test_welford_identical_values_var_zero():
    w = Welford.empty()
    for _ in range(50):
        w.add(7.5)
    assert w.n == 50
    assert w.var == 0.0
    np.testing.assert_allclose(w.mean, 7.5, rtol=RTOL, atol=0.0)


# ---------------------------------------------------------------------------
# 7. SlopeAgg vs numpy.polyfit
# ---------------------------------------------------------------------------
def test_slope_matches_polyfit():
    t = np.linspace(0.0, 10.0, 200)
    v = 3.5 * t + 1.2 + RNG.normal(scale=0.01, size=t.size)
    s = _slope_from(t, v)
    expected = float(np.polyfit(t, v, 1)[0])
    np.testing.assert_allclose(s.slope(), expected, rtol=RTOL, atol=0.0)


# ---------------------------------------------------------------------------
# 8. Absolute epoch timestamps must still be accurate
# ---------------------------------------------------------------------------
def test_slope_with_absolute_epoch_timestamps():
    t0 = 1_786_630_000.0
    t = t0 + np.linspace(0.0, 60.0, 300)
    v = -0.25 * (t - t0) + 1010.3
    s = _slope_from(t, v)
    # polyfit on absolute epoch loses precision; truth is relative time (§4.3).
    expected = float(np.polyfit(t - t0, v, 1)[0])
    np.testing.assert_allclose(s.slope(), expected, rtol=RTOL, atol=0.0)
    np.testing.assert_allclose(s.slope(), -0.25, rtol=RTOL, atol=0.0)


# ---------------------------------------------------------------------------
# 9. r² bounds and perfect linear fit
# ---------------------------------------------------------------------------
def test_slope_r2_in_unit_interval_and_perfect_line():
    t = np.linspace(0.0, 5.0, 50)
    v = 2.0 * t - 4.0
    s = _slope_from(t, v)
    r2 = s.r2()
    assert 0.0 <= r2 <= 1.0
    np.testing.assert_allclose(r2, 1.0, rtol=RTOL, atol=0.0)


# ---------------------------------------------------------------------------
# 10. SlopeAgg.merge associativity
# ---------------------------------------------------------------------------
def test_slope_merge_associative():
    t = np.linspace(10.0, 40.0, 90)
    v = 0.5 * t + RNG.normal(scale=0.05, size=t.size)
    chunks = [(t[0:30], v[0:30]), (t[30:60], v[30:60]), (t[60:90], v[60:90])]
    a, b, c = (_slope_from(ti, vi) for ti, vi in chunks)
    left = a.merge(b).merge(c)
    right = a.merge(b.merge(c))
    np.testing.assert_allclose(left.slope(), right.slope(), rtol=ASSOC_RTOL, atol=0.0)
    np.testing.assert_allclose(left.r2(), right.r2(), rtol=ASSOC_RTOL, atol=1e-12)


# ---------------------------------------------------------------------------
# 11. TDigest p95 within 1% of numpy
# ---------------------------------------------------------------------------
def test_tdigest_p95_within_one_percent():
    data = RNG.normal(loc=20.0, scale=5.0, size=100_000)
    td = TDigestAgg.empty()
    for x in data:
        td.add(float(x))
    got = td.percentile(95)
    expected = float(np.percentile(data, 95))
    rel = abs(got - expected) / abs(expected)
    assert rel < 0.01, f"p95 relative error {rel} (got={got}, expected={expected})"


# ---------------------------------------------------------------------------
# 12. PaneState.merge of 5 panes == direct computation
# ---------------------------------------------------------------------------
def test_pane_state_merge_five_panes_equals_direct():
    n_per_pane = 80
    t = np.linspace(0.0, 299.0, 5 * n_per_pane)
    sig_a = 30.0 + 0.01 * t + RNG.normal(scale=0.05, size=t.size)
    sig_b = 1010.0 + 0.002 * t + RNG.normal(scale=0.02, size=t.size)

    panes: list[PaneState] = []
    for i in range(5):
        sl = slice(i * n_per_pane, (i + 1) * n_per_pane)
        pane = PaneState.empty()
        for j in range(n_per_pane):
            idx = i * n_per_pane + j
            pane.add(
                float(t[idx]),
                {"a": float(sig_a[idx]), "b": float(sig_b[idx])},
                quality_flags=["OUT_OF_RANGE"] if j % 17 == 0 else [],
            )
        panes.append(pane)

    merged = panes[0]
    for p in panes[1:]:
        merged = merged.merge(p)

    direct = PaneState.empty()
    for i in range(t.size):
        flags = ["OUT_OF_RANGE"] if (i % n_per_pane) % 17 == 0 else []
        direct.add(float(t[i]), {"a": float(sig_a[i]), "b": float(sig_b[i])}, quality_flags=flags)

    assert merged.record_count == direct.record_count == t.size
    assert merged.quality_flag_counts == direct.quality_flag_counts

    for name in ("a", "b"):
        m_sig = merged.signals[name]
        d_sig = direct.signals[name]
        assert m_sig.welford.n == d_sig.welford.n
        np.testing.assert_allclose(m_sig.welford.mean, d_sig.welford.mean, rtol=RTOL)
        np.testing.assert_allclose(m_sig.welford.var, d_sig.welford.var, rtol=RTOL)
        np.testing.assert_allclose(m_sig.welford.min_v, d_sig.welford.min_v, rtol=RTOL)
        np.testing.assert_allclose(m_sig.welford.max_v, d_sig.welford.max_v, rtol=RTOL)
        np.testing.assert_allclose(m_sig.slope.slope(), d_sig.slope.slope(), rtol=RTOL)
        np.testing.assert_allclose(m_sig.slope.r2(), d_sig.slope.r2(), rtol=RTOL)
        np.testing.assert_allclose(m_sig.first, d_sig.first, rtol=RTOL)
        np.testing.assert_allclose(m_sig.last, d_sig.last, rtol=RTOL)
        # t-digest is approximate
        m_p95 = m_sig.tdigest.percentile(95)
        d_p95 = d_sig.tdigest.percentile(95)
        rel = abs(m_p95 - d_p95) / max(abs(d_p95), 1e-12)
        assert rel < 0.02, f"signal {name} p95 merge vs direct rel={rel}"


# ---------------------------------------------------------------------------
# 13. Property-based: associativity + min/max/count commutativity
# ---------------------------------------------------------------------------
finite_floats = st.floats(
    min_value=-1e6,
    max_value=1e6,
    allow_nan=False,
    allow_infinity=False,
    allow_subnormal=False,
)


@given(st.lists(finite_floats, min_size=1, max_size=80))
@settings(max_examples=40, deadline=None)
def test_welford_merge_associative_and_count_minmax_commutative(values: list[float]):
    n = len(values)
    i = n // 3
    j = 2 * n // 3
    a, b, c = values[:i], values[i:j], values[j:]
    wa, wb, wc = _welford_from(np.array(a)), _welford_from(np.array(b)), _welford_from(np.array(c))
    left = wa.merge(wb).merge(wc)
    right = wa.merge(wb.merge(wc))
    assert left.n == right.n == n
    np.testing.assert_allclose(left.mean, right.mean, rtol=1e-9, atol=1e-12)
    np.testing.assert_allclose(left.min_v, right.min_v, rtol=0.0, atol=0.0)
    np.testing.assert_allclose(left.max_v, right.max_v, rtol=0.0, atol=0.0)

    shuffled = list(values)
    shuffled.reverse()
    wr = _welford_from(np.array(shuffled))
    direct = _welford_from(np.array(values))
    assert wr.n == direct.n
    np.testing.assert_allclose(wr.min_v, direct.min_v)
    np.testing.assert_allclose(wr.max_v, direct.max_v)


def test_monoid_interface_and_slots():
    assert hasattr(Welford, "merge") and hasattr(Welford, "empty")
    assert hasattr(PaneState, "merge") and hasattr(PaneState, "empty")
    assert "__slots__" in Welford.__dict__
    assert "__slots__" in SlopeAgg.__dict__
    assert "__slots__" in TDigestAgg.__dict__
    assert "__slots__" in PaneState.__dict__
    assert "__slots__" in SignalAcc.__dict__


def test_welford_empty_merge_left_identity():
    data = _welford_from(np.array([1.0, 2.0, 3.0]))
    merged = Welford.empty().merge(data)
    assert merged.n == 3
    np.testing.assert_allclose(merged.mean, 2.0)


def test_slope_edge_cases_and_empty_merge():
    s = SlopeAgg.empty()
    assert s.slope() == 0.0
    assert s.r2() == 0.0
    s.add(1.0, 5.0)
    assert s.slope() == 0.0
    assert s.r2() == 0.0

    line = SlopeAgg.empty()
    line.add(0.0, 0.0)
    line.add(1.0, 1.0)
    np.testing.assert_allclose(line.merge(SlopeAgg.empty()).slope(), 1.0)
    np.testing.assert_allclose(SlopeAgg.empty().merge(line).slope(), 1.0)

    same_t = SlopeAgg.empty()
    same_t.add(3.0, 1.0)
    same_t.add(3.0, 9.0)
    assert same_t.slope() == 0.0
    assert same_t.r2() == 0.0

    const_v = SlopeAgg.empty()
    const_v.add(0.0, 4.0)
    const_v.add(1.0, 4.0)
    assert const_v.r2() == 1.0

    clamp = SlopeAgg.empty()
    clamp.add(0.0, 0.0)
    clamp.add(1.0, 1.0)
    clamp._m2_v = 1e-30
    assert clamp.r2() == 1.0


def test_tdigest_empty_percentile_and_merge_identity():
    empty = TDigestAgg.empty()
    assert empty.percentile(95) == 0.0
    filled = TDigestAgg.empty()
    filled.add(10.0)
    assert filled.merge(empty).percentile(50) == 10.0
    assert empty.merge(filled).percentile(50) == 10.0


def test_pane_merge_identity_and_disjoint_signals():
    left = PaneState.empty()
    left.add(0.0, {"x": 1.0})
    right = PaneState.empty()
    right.add(1.0, {"y": 2.0}, quality_flags=["STUCK_AT"])
    merged = left.merge(right)
    assert "x" in merged.signals and "y" in merged.signals
    assert merged.quality_flag_counts["STUCK_AT"] == 1
    assert PaneState.empty().merge(left).record_count == 1
    assert left.merge(PaneState.empty()).record_count == 1
    left.add(2.0, {"x": 3.0})  # existing signal path


def test_signal_acc_merge_empty():
    acc = SignalAcc()
    acc.add(0.0, 1.0)
    empty = SignalAcc()
    assert acc.merge(empty)._has and acc.merge(empty).first == 1.0
    assert empty.merge(acc)._has and empty.merge(acc).last == 1.0
