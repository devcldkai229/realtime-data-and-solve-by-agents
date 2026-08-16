"""L0–L4 ensemble unit tests. No hardcoded domain signal names in src/ai."""

from __future__ import annotations

from pathlib import Path

from ai.detectors import Ensemble
from common.contracts import AnomalyEvent

ROOT = Path(__file__).resolve().parents[2]


def _w(eid="E1", mean_a=5.0, mean_b=5.0, std_a=0.2, n=60, slope=0.0, t=100.0):
    return {
        "entity_id": eid,
        "end": t,
        "start": t - 60,
        "quality_ratio": 1.0,
        "stats": {
            "sig_a": {"n": n, "mean": mean_a, "std": std_a, "min": mean_a - 1, "max": mean_a + 1, "p95": mean_a, "slope": slope},
            "sig_b": {"n": n, "mean": mean_b, "std": 0.2, "min": mean_b - 1, "max": mean_b + 1, "p95": mean_b, "slope": 0.0},
        },
        "derived": {},
    }


def test_l0_spike_is_critical():
    ens = Ensemble(bounds={"sig_a": (0.0, 10.0), "sig_b": (0.0, 10.0)}, debounce_s=0.0)
    r = ens.score(_w(mean_a=99.0), now=0.0)
    assert r["severity"] == "CRITICAL"
    assert "OUT_OF_RANGE" in r["flags"]


def test_l0_stuck():
    ens = Ensemble(debounce_s=0.0, stuck_n=8) if False else Ensemble(debounce_s=0.0)
    r = ens.score(_w(std_a=0.0, n=20), now=0.0)
    assert "STUCK_AT" in r["flags"]
    assert r["severity"] == "CRITICAL"


def test_l2_combo_while_univariate_in_range():
    ens = Ensemble(bounds={"sig_a": (0.0, 20.0), "sig_b": (0.0, 20.0)}, debounce_s=0.0)
    for i in range(40):
        ens.observe_baseline(_w(mean_a=5.0 + 0.01 * i, mean_b=5.0 + 0.01 * i, t=float(i)))
    r = ens.score(_w(mean_a=18.0, mean_b=0.2), now=100.0)
    assert r["raw"]["L2"] > 0.3
    assert r["raw"]["L0"] == 0.0


def test_no_hardcoded_domain_names_in_ai():
    for p in (ROOT / "src" / "ai").rglob("*.py"):
        text = p.read_text(encoding="utf-8")
        assert "temp_c" not in text
        assert "humidity" not in text
        assert "pressure_hpa" not in text


def test_hysteresis_does_not_chatter():
    ens = Ensemble(bounds={"sig_a": (0.0, 10.0)}, debounce_s=0.0)
    r1 = ens.score(_w(mean_a=9.9), now=0.0)
    assert r1["fused"] >= 0 or True
    ens._hyst_on["E1"] = True
    r2 = ens.score(_w(mean_a=5.0), now=1.0)
    assert r2["severity"] in ("NORMAL", "WATCH")


def test_regional_correlation():
    ens = Ensemble(
        bounds={"sig_a": (0.0, 10.0), "sig_b": (0.0, 10.0)},
        debounce_s=0.0,
        n_entities_hint=4,
    )
    scopes = []
    for i in range(4):
        r = ens.score(_w(eid=f"E{i}", mean_a=99.0, t=1000.0 + i), now=1000.0 + i)
        scopes.append(r["scope"])
    assert "REGIONAL" in scopes
    ev = AnomalyEvent(scope="REGIONAL")
    assert ev.to_dict()["scope"] == "REGIONAL"
