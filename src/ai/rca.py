"""Root-cause analysis on a causal DAG with lag windows (§4.5 / Why 13)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml

DEFAULT_GRAPH = Path(__file__).resolve().parents[2] / "domain_pack" / "causal_graph.yaml"


def load_graph(path: str | Path | None = None) -> dict[str, Any]:
    p = Path(path) if path else DEFAULT_GRAPH
    with open(p, encoding="utf-8") as f:
        return yaml.safe_load(f) or {}


def _merge_edges(edges: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """EXPERT wins over DISCOVERED for the same (src, dst)."""
    best: dict[tuple[str, str], dict[str, Any]] = {}
    for e in edges:
        key = (str(e["src"]), str(e["dst"]))
        prev = best.get(key)
        if prev is None:
            best[key] = e
            continue
        if str(e.get("source") or "") == "EXPERT":
            best[key] = e
        elif str(prev.get("source") or "") != "EXPERT":
            best[key] = e
    return list(best.values())


def _active(nodes: list[dict], series: dict[str, list[tuple[float, float]]]) -> dict[str, float]:
    """node id -> first time it became active (mean/value above condition)."""
    out: dict[str, float] = {}
    for node in nodes:
        nid = str(node["id"])
        cond = node.get("condition") or {}
        thr = float(cond.get("gt", cond.get("threshold", float("-inf"))))
        pts = series.get(nid) or []
        for t, v in pts:
            if v > thr:
                out[nid] = float(t)
                break
    return out


def analyze(
    series: dict[str, list[tuple[float, float]]],
    shap: dict[str, float] | None = None,
    graph: dict[str, Any] | None = None,
    graph_path: str | Path | None = None,
) -> dict[str, Any]:
    g = graph or load_graph(graph_path)
    nodes = g.get("nodes") or []
    edges = _merge_edges(list(g.get("edges") or []))
    shap = shap or {}
    active = _active(nodes, series)
    valid: list[dict[str, Any]] = []
    inbound: set[str] = set()
    for e in edges:
        src, dst = str(e["src"]), str(e["dst"])
        if src not in active or dst not in active:
            continue
        lag = active[dst] - active[src]
        lo = float(e.get("lag_min") or 0)
        hi = float(e.get("lag_max") or 1e12)
        if lag <= 0 or lag < lo or lag > hi:
            continue
        valid.append({**e, "lag_s": lag})
        inbound.add(dst)
    roots = [n for n in active if n not in inbound]
    if not roots:
        roots = list(active)

    def rank(nid: str) -> float:
        t0 = min(active.values()) if active else 0.0
        early = 1.0 / (1.0 + max(0.0, active.get(nid, t0) - t0))
        st = max((float(e.get("strength") or 1.0) for e in valid if e["src"] == nid), default=1.0)
        return float(shap.get(nid, shap.get(f"{nid}:mean", 0.3))) * st * early

    roots.sort(key=rank, reverse=True)
    primary = roots[0] if roots else ""
    scores = [rank(r) for r in roots] or [1.0]
    conf = scores[0] / (sum(scores) + 1e-9)
    conf = min(1.0, max(1e-6, conf))
    chain = [{"src": e["src"], "dst": e["dst"], "lag_s": e["lag_s"]} for e in valid]
    chain.sort(key=lambda c: c["lag_s"])
    return {"primary": primary, "confidence": conf, "chain": chain, "active": active}
