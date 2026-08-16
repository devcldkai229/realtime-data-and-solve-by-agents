"""Lagged xcorr + Granger + transitive prune. EXPERT edges are not this module's job."""

from __future__ import annotations

import argparse
from itertools import permutations
from pathlib import Path

import numpy as np
import yaml


def lagged_xcorr(a: np.ndarray, b: np.ndarray, max_lag: int) -> tuple[int, float]:
    """Best lag>0 of a leading b (b[t] ~ a[t-lag])."""
    a = np.asarray(a, dtype=float)
    b = np.asarray(b, dtype=float)
    a = (a - a.mean()) / (a.std() + 1e-12)
    b = (b - b.mean()) / (b.std() + 1e-12)
    best_lag, best_r = 1, 0.0
    for lag in range(1, max_lag + 1):
        if lag >= len(a):
            break
        r = float(np.corrcoef(a[:-lag], b[lag:])[0, 1])
        if not np.isfinite(r):
            continue
        if abs(r) > abs(best_r):
            best_lag, best_r = lag, r
    return best_lag, best_r


def prune_transitive(edges: list[tuple[str, str]]) -> list[tuple[str, str]]:
    s = set(edges)
    nodes = {n for e in s for n in e}
    from collections import defaultdict

    fwd: dict[str, set[str]] = defaultdict(set)
    for a, b in s:
        fwd[a].add(b)
    drop: set[tuple[str, str]] = set()
    for a, c in list(s):
        for b in nodes:
            if b == a or b == c:
                continue
            if (a, b) in s and (b, c) in s:
                drop.add((a, c))
    return [e for e in edges if e not in drop]


def discover(
    series: dict[str, np.ndarray],
    *,
    max_lag: int = 80,
    r_min: float = 0.5,
    p_max: float = 0.01,
    dt_s: float = 10.0,
) -> dict:
    from statsmodels.tsa.stattools import grangercausalitytests

    names = sorted(series)
    raw: list[tuple[str, str, int, float]] = []
    for src, dst in permutations(names, 2):
        lag, r = lagged_xcorr(series[src], series[dst], max_lag)
        if lag <= 0 or abs(r) < r_min:
            continue
        pair = np.column_stack([series[dst], series[src]])
        try:
            import contextlib
            import io

            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                res = grangercausalitytests(pair, maxlag=[int(lag)], addconst=True)
            p = float(res[int(lag)][0]["ssr_ftest"][1])
        except Exception:
            continue
        if p < p_max:
            raw.append((src, dst, lag, r))
    pruned = prune_transitive([(a, b) for a, b, _, _ in raw])
    keep = {(a, b) for a, b in pruned}
    edges = []
    for src, dst, lag, r in raw:
        if (src, dst) not in keep:
            continue
        edges.append(
            {
                "src": src,
                "dst": dst,
                "lag_min": int(lag * dt_s * 0.7),
                "lag_max": int(lag * dt_s * 1.3),
                "lag_s": int(lag * dt_s),
                "strength": abs(r),
                "source": "DISCOVERED",
            }
        )
    return {"nodes": [{"id": n, "condition": {"gt": 0.5}} for n in names], "edges": edges}


def _read_csv(path: Path) -> tuple[dict[str, np.ndarray], float]:
    import csv

    with open(path, encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(f))
    if not rows:
        return {}, 10.0
    keys = [k for k in rows[0] if k != "t"]
    series = {k: np.array([float(r[k]) for r in rows], dtype=float) for k in keys}
    dt = 10.0
    if "t" in rows[0] and len(rows) > 1:
        dt = max(1e-6, float(rows[1]["t"]) - float(rows[0]["t"]))
    return series, dt


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--input", required=True)
    p.add_argument("--out", required=True)
    p.add_argument("--max-lag", type=int, default=80)
    args = p.parse_args()
    series, dt = _read_csv(Path(args.input))
    g = discover(series, max_lag=args.max_lag, dt_s=dt)
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text(yaml.safe_dump(g, sort_keys=False), encoding="utf-8")
    print(args.out)


if __name__ == "__main__":
    main()
