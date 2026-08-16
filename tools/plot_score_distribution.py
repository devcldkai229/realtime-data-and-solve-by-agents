#!/usr/bin/env python3
"""Histogram of fused scores (not all 0 / all 1)."""

from __future__ import annotations

import argparse
from pathlib import Path

from ai.detectors import Ensemble
from inject_anomaly import _normal, generate


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--out", default="tmp/scores.png")
    args = p.parse_args()
    try:
        import matplotlib

        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
    except ImportError:
        print("matplotlib not installed; skip plot")
        return
    ens = Ensemble(bounds={"sig_a": (0.0, 12.0), "sig_b": (0.0, 12.0)}, debounce_s=0.0)
    for i in range(40):
        ens.observe_baseline(_normal("B", 1_600_000_000.0 + i * 60))
    wins, _ = generate(["spike", "stuck"], n=15, entities=3)
    scores = [ens.score(w, now=w["end"])["fused"] for w in wins]
    scores += [ens.score(_normal("B", 1_700_000_000.0 + i * 60), now=0.0)["fused"] for i in range(15)]
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    plt.hist(scores, bins=20)
    plt.xlabel("fused")
    plt.tight_layout()
    plt.savefig(args.out)
    print(args.out, "n", len(scores), "min", min(scores), "max", max(scores))
    if min(scores) == max(scores):
        raise SystemExit("degenerate scores")


if __name__ == "__main__":
    main()
