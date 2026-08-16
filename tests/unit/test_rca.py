"""RCA chain lag_s > 0 and SHAP weights sum ~ 1."""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np

from ai.explain import explain
from ai.rca import analyze, load_graph
from test_rca import run

FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "incident_storm.json"


def test_shap_sums_to_one():
    names = ["A:mean", "B:mean", "C:mean"]
    x = np.array([2.0, 1.0, 0.5])
    hat = np.array([0.1, 0.1, 0.1])
    top = explain(x, names, ae_recon=hat, severity="WARNING", state_changed=True)
    assert len(top) >= 3
    assert abs(sum(w for _, w in top) - 1.0) < 0.2


def test_rca_chain_lags_positive():
    data = json.loads(FIXTURE.read_text(encoding="utf-8"))
    out = run(data)
    assert out["rca"]["primary"]
    assert 0 < out["rca"]["confidence"] <= 1
    assert out["rca"]["chain"]
    for e in out["rca"]["chain"]:
        assert e["lag_s"] > 0
    lo, hi = out["forecast"]["ci95"]
    assert lo < out["forecast"]["point"] < hi


def test_expert_wins_discovered():
    g = load_graph()
    g = {
        "nodes": g["nodes"],
        "edges": [
            {"src": "A", "dst": "B", "lag_min": 1, "lag_max": 10, "strength": 0.1, "source": "DISCOVERED"},
            {"src": "A", "dst": "B", "lag_min": 200, "lag_max": 400, "strength": 1.0, "source": "EXPERT"},
        ],
    }
    series = {"A": [(0, 2.0)], "B": [(300, 2.0)], "C": [(900, 0.0)]}
    r = analyze(series, shap={"A": 1.0}, graph=g)
    assert any(e["src"] == "A" and e["dst"] == "B" and e["lag_s"] == 300 for e in r["chain"])


def test_no_temp_c_in_gd10():
    root = Path("src/ai")
    for name in ("explain.py", "rca.py", "causal_discovery.py", "forecast.py"):
        text = (root / name).read_text(encoding="utf-8")
        assert "temp_c" not in text
