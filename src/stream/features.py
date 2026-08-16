"""Feature vector from pane stats + fast-lane snapshot. Signal names are runtime keys."""

from __future__ import annotations

import math
from datetime import datetime, timezone

import numpy as np

from stream.aggregates import PaneState, SignalAcc

_STAT_KEYS = (
    "mean",
    "std",
    "p95",
    "range",
    "slope_1m",
    "slope_5m",
    "r2_5m",
    "robust_z",
    "ewma_diff",
    "kalman_nis",
)


def _acc_stats(acc: SignalAcc) -> dict[str, float]:
    w = acc.welford
    rng = 0.0 if w.n == 0 else (w.max_v - w.min_v)
    return {
        "mean": w.mean,
        "std": w.std,
        "p95": acc.tdigest.percentile(95),
        "range": rng,
        "slope_1m": acc.slope.slope(),
        "r2_1m": acc.slope.r2(),
    }


def _hour_trig(event_time: float) -> tuple[float, float]:
    dt = datetime.fromtimestamp(event_time, tz=timezone.utc)
    frac = (dt.hour + dt.minute / 60.0 + dt.second / 3600.0) / 24.0
    ang = 2.0 * math.pi * frac
    return math.sin(ang), math.cos(ang)


def _cosine(a: np.ndarray, b: np.ndarray) -> float:
    na = float(np.linalg.norm(a))
    nb = float(np.linalg.norm(b))
    if na == 0.0 or nb == 0.0:
        return 0.0
    return float(np.dot(a, b) / (na * nb))


def build_features(
    pane: PaneState,
    *,
    event_time: float,
    fastlane_snap: dict[str, dict[str, float]] | None = None,
    quality_ratio: float = 1.0,
    pane_5m: PaneState | None = None,
    max_dim: int = 200,
) -> tuple[np.ndarray, list[str]]:
    snap = fastlane_snap or {}
    names: list[str] = []
    values: list[float] = []
    signal_order = sorted(pane.signals)
    sig_vecs: dict[str, np.ndarray] = {}

    for sig in signal_order:
        acc = pane.signals[sig]
        st = _acc_stats(acc)
        acc5 = (pane_5m.signals.get(sig) if pane_5m is not None else None) or acc
        fl = snap.get(sig) or {}
        feats = {
            "mean": st["mean"],
            "std": st["std"],
            "p95": st["p95"],
            "range": st["range"],
            "slope_1m": st["slope_1m"],
            "slope_5m": acc5.slope.slope(),
            "r2_5m": acc5.slope.r2(),
            "robust_z": float(fl.get("robust_z") or 0.0),
            "ewma_diff": float(fl.get("ewma_diff") or 0.0),
            "kalman_nis": float(fl.get("kalman_nis") or 0.0),
        }
        sig_vecs[sig] = np.array([feats["mean"], feats["std"], feats["p95"], feats["range"]], dtype=float)
        for k in _STAT_KEYS:
            names.append(f"{sig}:{k}")
            values.append(float(feats[k]))

    for i, a in enumerate(signal_order):
        for b in signal_order[i + 1 :]:
            names.append(f"corr:{a}:{b}")
            values.append(_cosine(sig_vecs[a], sig_vecs[b]))

    hs, hc = _hour_trig(event_time)
    names.extend(["hour_sin", "hour_cos", "quality_ratio"])
    values.extend([hs, hc, float(quality_ratio)])

    if len(names) > max_dim:
        drop_sig: set[str] = set()
        for sig in signal_order:
            if pane.signals[sig].welford.std < 1e-12:
                drop_sig.add(sig)
        kept_sigs = [s for s in signal_order if s not in drop_sig]
        for i, a in enumerate(kept_sigs):
            for b in kept_sigs[i + 1 :]:
                if abs(_cosine(sig_vecs[a], sig_vecs[b])) > 0.95:
                    drop_sig.add(b)
        keep_idx = []
        for i, n in enumerate(names):
            prefix = n.split(":", 1)[0]
            if n.startswith("corr:"):
                _, a, b = n.split(":", 2)
                if a in drop_sig or b in drop_sig:
                    continue
            elif prefix in drop_sig:
                continue
            keep_idx.append(i)
        names = [names[i] for i in keep_idx]
        values = [values[i] for i in keep_idx]
        if len(names) > max_dim:
            names = names[:max_dim]
            values = values[:max_dim]

    return np.asarray(values, dtype=float), names
