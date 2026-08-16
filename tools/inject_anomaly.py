#!/usr/bin/env python3
"""Synthetic AggWindow faults: spike, drift, stuck, flatline, correlated."""

from __future__ import annotations

import argparse
import json
from pathlib import Path


def _win(eid: str, t: float, stats: dict, *, is_anomaly: bool = False) -> dict:
    w = {
        "entity_id": eid,
        "window_type": "1m",
        "start": t,
        "end": t + 60.0,
        "record_count": 60,
        "quality_ratio": 1.0,
        "stats": stats,
        "derived": {},
        "is_anomaly": is_anomaly,
    }
    return w


def _normal(eid: str, t: float, a: float = 5.0, b: float = 5.0) -> dict:
    return _win(
        eid,
        t,
        {
            "sig_a": {"n": 60, "mean": a, "std": 0.2, "min": a - 0.5, "max": a + 0.5, "p95": a + 0.3, "slope": 0.0},
            "sig_b": {"n": 60, "mean": b, "std": 0.2, "min": b - 0.5, "max": b + 0.5, "p95": b + 0.3, "slope": 0.0},
        },
    )


def generate(scenarios: list[str], n: int = 20, entities: int = 4) -> tuple[list[dict], list[dict]]:
    windows: list[dict] = []
    truth: list[dict] = []
    t0 = 1_700_000_000.0
    ids = [f"E{i}" for i in range(entities)]
    k = 0
    for sc in scenarios:
        for i in range(n):
            eid = ids[i % entities]
            t = t0 + k * 60.0
            k += 1
            if sc == "spike":
                w = _normal(eid, t, a=80.0, b=5.0)
            elif sc == "drift":
                w = _normal(eid, t, a=5.0 + i * 0.8, b=5.0)
                w["stats"]["sig_a"]["slope"] = 2.0
            elif sc == "stuck":
                w = _normal(eid, t)
                w["stats"]["sig_a"]["std"] = 0.0
                w["stats"]["sig_a"]["min"] = 5.0
                w["stats"]["sig_a"]["max"] = 5.0
            elif sc == "flatline":
                w = _normal(eid, t)
                w["stats"]["sig_a"]["std"] = 0.0
                w["stats"]["sig_b"]["std"] = 0.0
            elif sc == "correlated":
                w = _normal(eid, t, a=9.5, b=9.5)
            else:
                w = _normal(eid, t)
            w["scenario"] = sc
            windows.append(w)
            truth.append({"entity_id": eid, "t": t, "scenario": sc, "label": 1})
    return windows, truth


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--scenarios", default="spike,drift,stuck,flatline,correlated")
    p.add_argument("--n", type=int, default=20)
    p.add_argument("--entities", type=int, default=4)
    p.add_argument("--out", default="tmp/injected.json")
    p.add_argument("--truth", default="tmp/injected_truth.json")
    args = p.parse_args()
    sc = [s.strip() for s in args.scenarios.split(",") if s.strip()]
    windows, truth = generate(sc, n=args.n, entities=args.entities)
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text(json.dumps(windows), encoding="utf-8")
    Path(args.truth).write_text(json.dumps(truth), encoding="utf-8")
    print(f"wrote {len(windows)} windows -> {args.out}")


if __name__ == "__main__":
    main()
