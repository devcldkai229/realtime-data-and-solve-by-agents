#!/usr/bin/env python3
"""Emit SHAP + RCA + forecast JSON for an incident fixture."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np

from ai.explain import explain
from ai.forecast import forecast_series
from ai.rca import analyze


def run(fixture: dict) -> dict:
    names = list(fixture.get("feature_names") or ["f0", "f1", "f2"])
    x = np.asarray(fixture.get("x") or [1.0, 0.5, 0.2], dtype=float)
    recon = fixture.get("ae_recon")
    shap_top = explain(
        x,
        names,
        ae_recon=np.asarray(recon, dtype=float) if recon is not None else None,
        severity=str(fixture.get("severity") or "WARNING"),
        state_changed=bool(fixture.get("state_changed", True)),
    )
    series = {}
    for nid, pts in (fixture.get("series") or {}).items():
        series[nid] = [(float(t), float(v)) for t, v in pts]
    shap_map = dict(fixture.get("shap") or {n.split(":")[0]: w for n, w in shap_top})
    rca = analyze(series, shap=shap_map)
    fc = forecast_series(
        fixture.get("forecast_values") or [1.0, 1.1, 1.2, 1.3],
        dt=1.0,
        threshold=float(fixture.get("forecast_threshold") or 2.0),
    )
    return {"shap_top": shap_top, "rca": rca, "forecast": fc}


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--incident-fixture", required=True)
    args = p.parse_args()
    data = json.loads(Path(args.incident_fixture).read_text(encoding="utf-8"))
    print(json.dumps(run(data)))


if __name__ == "__main__":
    main()
