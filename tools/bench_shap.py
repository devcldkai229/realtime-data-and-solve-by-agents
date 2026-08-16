#!/usr/bin/env python3
"""TreeExplainer latency; expect < 10 ms/sample."""

from __future__ import annotations

import time

import numpy as np
from sklearn.ensemble import IsolationForest

from ai.explain import iforest_shap


def main() -> None:
    rng = np.random.default_rng(0)
    X = rng.normal(size=(80, 6))
    model = IsolationForest(random_state=42, contamination="auto").fit(X)
    names = [f"f{i}" for i in range(6)]
    # warmup
    iforest_shap(X[0], names, model, background=X[:20])
    t0 = time.perf_counter()
    n = 30
    for i in range(n):
        iforest_shap(X[i], names, model, background=X[:20])
    ms = (time.perf_counter() - t0) / n * 1000
    print(f"shap {ms:.3f} ms/sample")
    if ms >= 10:
        raise SystemExit("SHAP too slow")


if __name__ == "__main__":
    main()
