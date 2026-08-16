"""Unit tests for WindowManager (GĐ 2). Fake clocks only — no time.time()."""

from __future__ import annotations

import math

import numpy as np
import pytest

from stream.aggregates import PaneState
from stream.windows import WindowManager

PANE = 60.0
DELTA = 5.0
ENTITY = "e1"


def _pane_start(event_time: float, size: float = PANE) -> float:
    return math.floor(event_time / size) * size


def _make(adaptive: bool = False, **kwargs) -> WindowManager:
    wm = WindowManager(pane_size_s=PANE, delta_s=DELTA, adaptive_delta=adaptive, **kwargs)
    wm.on_close = lambda *a, **k: None  # type: ignore[method-assign]
    wm.on_late = lambda *a, **k: None  # type: ignore[method-assign]
    return wm


def _record_close(wm: WindowManager) -> list[tuple]:
    calls: list[tuple] = []

    def on_close(entity_id, window_end, pane, corrected):
        calls.append((entity_id, window_end, pane, corrected))

    wm.on_close = on_close  # type: ignore[method-assign]
    return calls


def _record_late(wm: WindowManager) -> list[tuple]:
    calls: list[tuple] = []

    def on_late(entity_id, event_time, payload):
        calls.append((entity_id, event_time, payload))

    wm.on_late = on_late  # type: ignore[method-assign]
    return calls


# ---------------------------------------------------------------------------
# 1. In-order events land in the correct pane
# ---------------------------------------------------------------------------
def test_in_order_events_update_correct_pane():
    wm = _make()
    times = (1000.0, 1030.0, 1060.0)
    for t in times:
        wm.on_event(ENTITY, t, t, {"x": 1.0}, None)
    panes = wm.panes[ENTITY]
    assert panes[_pane_start(1000.0)].record_count == 1
    assert panes[_pane_start(1030.0)].record_count == 2  # 1030 and 1060 share pane 1020


# ---------------------------------------------------------------------------
# 2. watermark == max(event_time) - delta
# ---------------------------------------------------------------------------
def test_watermark_is_max_event_time_minus_delta():
    wm = _make(adaptive=False)
    seen = []
    for t in (1000.0, 1010.0, 1040.0):
        seen.append(t)
        wm.on_event(ENTITY, t, t, {"x": 1.0}, None)
        assert wm.watermark == pytest.approx(max(seen) - DELTA)


# ---------------------------------------------------------------------------
# 3. Pane does not close while window_end > watermark
# ---------------------------------------------------------------------------
def test_pane_does_not_close_when_window_end_exceeds_watermark():
    wm = _make(adaptive=False)
    closes = _record_close(wm)
    wm.on_event(ENTITY, 1000.0, 1000.0, {"x": 1.0}, None)
    window_end = _pane_start(1000.0) + PANE  # 1020
    assert window_end > wm.watermark
    assert closes == []


# ---------------------------------------------------------------------------
# 4. Pane closes once when window_end <= watermark
# ---------------------------------------------------------------------------
def test_pane_closes_once_when_watermark_passes_window_end():
    wm = _make(adaptive=False)
    closes = _record_close(wm)
    wm.on_event(ENTITY, 1000.0, 1000.0, {"x": 1.0}, None)  # pane 960..1020
    wm.on_event(ENTITY, 1025.0, 1025.0, {"x": 1.0}, None)  # wm = 1020 → close 1020
    first = [c for c in closes if c[1] == 1020.0]
    assert len(first) == 1
    assert first[0][0] == ENTITY
    assert first[0][3] is False
    n_after_first = len(closes)
    wm.on_event(ENTITY, 1030.0, 1030.0, {"x": 1.0}, None)
    assert len([c for c in closes if c[1] == 1020.0 and c[3] is False]) == 1
    assert len(closes) >= n_after_first


# ---------------------------------------------------------------------------
# 5. Out-of-order but within delta → correct pane, not late
# ---------------------------------------------------------------------------
def test_out_of_order_within_delta_is_not_late():
    wm = _make(adaptive=False)
    lates = _record_late(wm)
    wm.on_event(ENTITY, 1000.0, 1000.0, {"x": 1.0}, None)  # wm = 995
    wm.on_event(ENTITY, 997.0, 1001.0, {"x": 2.0}, None)  # 997 >= 995, pane 960
    assert lates == []
    assert wm.panes[ENTITY][_pane_start(997.0)].record_count == 2


# ---------------------------------------------------------------------------
# 6. After close, within allowed_lateness → correct + on_close(corrected=True)
# ---------------------------------------------------------------------------
def test_late_within_allowed_lateness_corrects_and_recloses():
    wm = _make(adaptive=False, allowed_lateness_s=120)
    closes = _record_close(wm)
    wm.on_event(ENTITY, 1000.0, 1000.0, {"x": 1.0}, None)
    wm.on_event(ENTITY, 1025.0, 1025.0, {"x": 1.0}, None)  # closes pane ending 1020
    assert any(c[1] == 1020.0 and c[3] is False for c in closes)
    before = wm.panes[ENTITY][_pane_start(1000.0)].record_count
    wm.on_event(ENTITY, 1010.0, 1030.0, {"x": 9.0}, None)
    assert wm.panes[ENTITY][_pane_start(1010.0)].record_count == before + 1
    assert any(c[1] == 1020.0 and c[3] is True for c in closes)


# ---------------------------------------------------------------------------
# 7. Beyond allowed_lateness → on_late, no on_close
# ---------------------------------------------------------------------------
def test_event_beyond_allowed_lateness_is_late():
    wm = _make(adaptive=False, allowed_lateness_s=120)
    closes = _record_close(wm)
    lates = _record_late(wm)
    wm.on_event(ENTITY, 1000.0, 1000.0, {"x": 1.0}, None)
    wm.on_event(ENTITY, 2000.0, 2000.0, {"x": 1.0}, None)  # wm = 1995, pane 960 dropped
    n_close = len(closes)
    wm.on_event(ENTITY, 1005.0, 2001.0, {"x": 1.0}, None)
    assert len(lates) == 1
    assert lates[0][0] == ENTITY
    assert lates[0][1] == 1005.0
    assert len(closes) == n_close


# ---------------------------------------------------------------------------
# 8. Idle timeout advances watermark by processing time
# ---------------------------------------------------------------------------
def test_idle_timeout_advances_watermark_and_closes_panes():
    wm = _make(adaptive=False, idle_timeout_s=30)
    closes = _record_close(wm)
    wm.on_event(ENTITY, 1000.0, 1000.0, {"x": 1.0}, None)
    assert wm.watermark_idle_advances == 0
    assert closes == []
    wm.tick(1000.0 + 30.0 + 1.0)  # 1031; now - delta = 1026 >= 1020
    assert wm.watermark_idle_advances >= 1
    assert wm.watermark >= 1020.0
    assert any(c[1] == 1020.0 for c in closes)


# ---------------------------------------------------------------------------
# 9. Entities are independent
# ---------------------------------------------------------------------------
def test_entities_are_independent():
    wm = _make(adaptive=False)
    closes = _record_close(wm)
    wm.on_event("A", 1000.0, 1000.0, {"x": 1.0}, None)
    wm.on_event("B", 1000.0, 1000.0, {"x": 1.0}, None)
    wm.on_event("A", 1025.0, 1025.0, {"x": 1.0}, None)
    assert any(c[0] == "A" and c[1] == 1020.0 for c in closes)
    assert not any(c[0] == "B" for c in closes)
    assert _pane_start(1000.0) in wm.panes["B"]
    assert wm.panes["B"][_pane_start(1000.0)].record_count == 1


# ---------------------------------------------------------------------------
# 10. sliding(5) == merge of last 5 panes == direct PaneState
# ---------------------------------------------------------------------------
def test_sliding_equals_merge_of_five_panes_and_direct():
    wm = _make(adaptive=False, allowed_lateness_s=1000)
    rng = np.random.default_rng(0)
    t0 = 1200.0
    n_per = 10
    records: list[tuple[float, float]] = []
    for i in range(5 * n_per):
        t = t0 + i * 6.0  # 6s step → 10 samples / 60s pane
        v = 20.0 + 0.01 * i + float(rng.normal(scale=0.01))
        records.append((t, v))
        wm.on_event(ENTITY, t, t, {"x": v}, None)

    merged = wm.sliding(ENTITY, 5)
    starts = sorted(wm.panes[ENTITY])[-5:]
    from_panes = PaneState.empty()
    for s in starts:
        from_panes = from_panes.merge(wm.panes[ENTITY][s])
    assert merged.record_count == from_panes.record_count == 5 * n_per
    np.testing.assert_allclose(
        merged.signals["x"].welford.mean,
        from_panes.signals["x"].welford.mean,
        rtol=1e-9,
    )

    direct = PaneState.empty()
    for t, v in records:
        direct.add(t, {"x": v})
    np.testing.assert_allclose(
        merged.signals["x"].welford.mean,
        direct.signals["x"].welford.mean,
        rtol=1e-9,
    )
    np.testing.assert_allclose(
        merged.signals["x"].slope.slope(),
        direct.signals["x"].slope.slope(),
        rtol=1e-9,
    )


# ---------------------------------------------------------------------------
# 11. Panes past allowed_lateness are evicted
# ---------------------------------------------------------------------------
def test_old_panes_evicted_beyond_allowed_lateness():
    wm = _make(adaptive=False, allowed_lateness_s=120)
    wm.on_event(ENTITY, 1000.0, 1000.0, {"x": 1.0}, None)
    assert len(wm.panes[ENTITY]) == 1
    wm.on_event(ENTITY, 2000.0, 2000.0, {"x": 1.0}, None)
    remaining = wm.panes.get(ENTITY, {})
    old_start = _pane_start(1000.0)
    assert old_start not in remaining
    assert len(remaining) >= 1


# ---------------------------------------------------------------------------
# 12. Adaptive delta ≈ p99 of lognormal delay, clamped to [1, 30]
# ---------------------------------------------------------------------------
def test_adaptive_delta_tracks_p99_and_clamps():
    wm = _make(adaptive=True)
    rng = np.random.default_rng(123)
    delays = rng.lognormal(mean=0.8, sigma=0.4, size=1000)
    t0 = 10_000.0
    for i, d in enumerate(delays):
        et = t0 + i
        wm.on_event(ENTITY, et, et + float(d), {"x": 1.0}, None)
    p99 = float(np.percentile(delays, 99))
    expected = min(30.0, max(1.0, p99))
    assert 1.0 <= wm.delta <= 30.0
    assert wm.delta == pytest.approx(expected, rel=0.10)


def test_watermark_poisoning():
    wm = _make(adaptive=False)
    for t in range(1000, 1060):
        wm.on_event("A", float(t), float(t), {"x": 1.0}, None)
    before = wm.watermark
    wm.on_event("A", 9_999_999_999.0, 1060.0, {"x": 1.0}, None)
    assert wm.watermark < 2000
    assert wm.watermark == pytest.approx(before)
    assert wm.watermark_jumps_rejected == 1


def test_idle_gap_still_advances_watermark():
    wm = _make(adaptive=False)
    wm.on_event(ENTITY, 1000.0, 1000.0, {"x": 1.0}, None)
    wm.on_event(ENTITY, 1600.0, 1600.0, {"x": 1.0}, None)
    assert wm.watermark == pytest.approx(1600.0 - DELTA)
    assert wm.watermark_jumps_rejected == 0
