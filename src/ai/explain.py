"""SHAP TreeExplainer + AE reconstruction contributions. No KernelExplainer."""

from __future__ import annotations

from typing import Any

import numpy as np

_EXPLAINER_CACHE: dict[int, Any] = {}


def _normalize(pairs: list[tuple[str, float]], k: int = 8) -> list[tuple[str, float]]:
    pairs = [(n, abs(float(w))) for n, w in pairs if n]
    if not pairs:
        return []
    pairs.sort(key=lambda x: -x[1])
    pairs = pairs[: max(k, 3)]
    s = sum(w for _, w in pairs)
    if s <= 0:
        u = 1.0 / len(pairs)
        return [(n, u) for n, _ in pairs]
    return [(n, w / s) for n, w in pairs]


def ae_contributions(x: np.ndarray, xhat: np.ndarray, names: list[str]) -> list[tuple[str, float]]:
    err = (np.asarray(x, dtype=float) - np.asarray(xhat, dtype=float)) ** 2
    return _normalize(list(zip(names, err.tolist(), strict=False)))


def iforest_shap(
    x: np.ndarray,
    names: list[str],
    model: Any,
    background: np.ndarray | None = None,
) -> list[tuple[str, float]]:
    import shap

    key = id(model)
    explainer = _EXPLAINER_CACHE.get(key)
    if explainer is None:
        bg = background if background is not None else np.zeros((1, x.size))
        explainer = shap.TreeExplainer(model, data=bg)
        _EXPLAINER_CACHE[key] = explainer
    sv = explainer.shap_values(np.asarray(x, dtype=float).reshape(1, -1))
    arr = np.asarray(sv)
    if arr.ndim > 1:
        arr = arr[0]
    return _normalize(list(zip(names, arr.tolist(), strict=False)))


def explain(
    x: np.ndarray,
    names: list[str],
    *,
    iforest: Any | None = None,
    background: np.ndarray | None = None,
    ae_recon: np.ndarray | None = None,
    severity: str = "WARNING",
    state_changed: bool = True,
) -> list[tuple[str, float]]:
    """Return shap_top. Skip unless WARNING+ and state change."""
    if severity not in ("WARNING", "CRITICAL") or not state_changed:
        return []
    if iforest is not None:
        return iforest_shap(x, names, iforest, background=background)
    if ae_recon is not None:
        return ae_contributions(x, ae_recon, names)
    mag = np.abs(np.asarray(x, dtype=float))
    return _normalize(list(zip(names, mag.tolist(), strict=False)))
