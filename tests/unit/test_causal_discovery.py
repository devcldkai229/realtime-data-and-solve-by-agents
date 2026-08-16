"""Causal discovery finds A->B, B->C and prunes A->C."""

from __future__ import annotations

import numpy as np

from ai.causal_discovery import discover, prune_transitive
from gen_causal_fixture import generate, parse_edges


def test_prune_transitive():
    edges = [("A", "B"), ("B", "C"), ("A", "C")]
    assert set(prune_transitive(edges)) == {("A", "B"), ("B", "C")}


def test_discover_known_chain():
    cols, mat = generate(parse_edges("A->B:300,B->C:600"), dt=10.0, n=500)
    names = cols[1:]
    series = {nm: mat[:, i + 1] for i, nm in enumerate(names)}
    g = discover(series, max_lag=80, dt_s=10.0)
    found = {(e["src"], e["dst"]) for e in g["edges"]}
    assert ("A", "B") in found and ("B", "C") in found
    assert ("A", "C") not in found
