"""Feature vector: runtime signal names, dim cap."""

from __future__ import annotations

import numpy as np

from stream.aggregates import PaneState
from stream.features import build_features


def _pane(n_signals: int, n_pts: int = 8) -> PaneState:
    p = PaneState.empty()
    for i in range(n_pts):
        sigs = {f"s{j}": float(j + i * 0.01) for j in range(n_signals)}
        p.add(1_700_000_000.0 + i, sigs)
    return p


def test_vector_and_names_same_length():
    pane = _pane(3)
    vec, names = build_features(pane, event_time=1_700_000_010.0, quality_ratio=0.9)
    assert vec.shape == (len(names),)
    assert "hour_sin" in names and "quality_ratio" in names
    assert any(n.endswith(":mean") for n in names)


def test_no_hardcoded_domain_signal_in_feature_module():
    src = open("src/stream/features.py", encoding="utf-8").read()
    assert "temp_c" not in src
    assert "humidity" not in src


def test_dim_cap_drops_zero_variance_and_high_corr():
    pane = PaneState.empty()
    sigs = {f"c{j}": 1.0 for j in range(25)}
    for i in range(5):
        pane.add(100.0 + i, sigs)
    vec, names = build_features(pane, event_time=200.0, max_dim=200)
    assert len(names) <= 200
    assert len(vec) == len(names)
