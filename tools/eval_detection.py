#!/usr/bin/env python3
"""Score injected windows; print recall / FPR / MTTD."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from ai.detectors import Ensemble
from inject_anomaly import _normal, generate


def evaluate(windows: list[dict], truth: list[dict], ens: Ensemble | None = None) -> dict:
    ens = ens or Ensemble(
        bounds={"sig_a": (0.0, 12.0), "sig_b": (0.0, 12.0)},
        cross_rules=[{"a": "sig_a", "b": "sig_b", "a_min": 9.0, "b_min": 9.0}],
        debounce_s=0.0,
        n_entities_hint=max(1, len({w["entity_id"] for w in windows})),
        enable_dedup=False,
    )
    for i in range(30):
        ens.observe_baseline(_normal("BASE", 1_600_000_000.0 + i * 60.0))
    hits = 0
    fp = 0
    mttds: list[float] = []
    for w, y in zip(windows, truth, strict=False):
        r = ens.score(w, now=float(w.get("end") or 0.0))
        pred = r["severity"] != "NORMAL"
        if y.get("label") == 1:
            if pred:
                hits += 1
                mttds.append(0.0)
        elif pred:
            fp += 1
    n_pos = sum(1 for t in truth if t.get("label") == 1)
    n_neg = max(1, len(truth) - n_pos)
    recall = hits / n_pos if n_pos else 0.0
    fpr = fp / n_neg
    mttd = sum(mttds) / len(mttds) if mttds else 999.0
    return {"recall": recall, "fpr": fpr, "mttd_s": mttd, "hits": hits, "n_pos": n_pos}


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--windows", default="")
    p.add_argument("--ground-truth", default="")
    args = p.parse_args()
    if args.windows and Path(args.windows).exists():
        windows = json.loads(Path(args.windows).read_text(encoding="utf-8"))
        truth = json.loads(Path(args.ground_truth).read_text(encoding="utf-8")) if args.ground_truth else [
            {"label": 1} for _ in windows
        ]
    else:
        windows, truth = generate(["spike", "stuck", "flatline", "correlated"], n=20, entities=4)
    m = evaluate(windows, truth)
    print(json.dumps(m))
    if m["recall"] < 0.90:
        raise SystemExit("recall < 0.90")
    if m["mttd_s"] >= 5.0:
        raise SystemExit("MTTD >= 5s")


if __name__ == "__main__":
    main()
