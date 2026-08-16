#!/usr/bin/env python3
"""Generate CSV with known lagged causal edges, e.g. A->B:300,B->C:600 (seconds)."""

from __future__ import annotations

import argparse
import csv
from pathlib import Path

import numpy as np


def parse_edges(spec: str) -> list[tuple[str, str, float]]:
    out = []
    for part in spec.split(","):
        part = part.strip()
        if not part:
            continue
        ab, lag = part.split(":")
        src, dst = ab.split("->")
        out.append((src.strip(), dst.strip(), float(lag)))
    return out


def generate(edges: list[tuple[str, str, float]], dt: float = 10.0, n: int = 500) -> tuple[list[str], np.ndarray]:
    names: list[str] = []
    for a, b, _ in edges:
        if a not in names:
            names.append(a)
        if b not in names:
            names.append(b)
    rng = np.random.default_rng(0)
    data = {nm: rng.normal(0, 0.05, size=n) for nm in names}
    root = edges[0][0]
    data[root] = np.sin(np.linspace(0, 12, n)) + rng.normal(0, 0.02, size=n)
    for src, dst, lag_s in edges:
        lag = max(1, int(round(lag_s / dt)))
        shifted = np.zeros(n)
        shifted[lag:] = data[src][:-lag]
        data[dst] = shifted + rng.normal(0, 0.02, size=n)
    t = np.arange(n) * dt
    cols = ["t", *names]
    mat = np.column_stack([t] + [data[nm] for nm in names])
    return cols, mat


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--edges", default="A->B:300,B->C:600")
    p.add_argument("--out", default="tmp/causal.csv")
    p.add_argument("--dt", type=float, default=10.0)
    args = p.parse_args()
    cols, mat = generate(parse_edges(args.edges), dt=args.dt)
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    with open(args.out, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(cols)
        w.writerows(mat.tolist())
    print(args.out)


if __name__ == "__main__":
    main()
