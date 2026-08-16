"""Tool registry. Calls outside allowlist → AUTHORIZATION_DENIED, no crash."""

from __future__ import annotations

import logging
import math
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

import yaml

from common.metrics import seal_guardrail_verdicts_total

log = logging.getLogger("agent.tools")
ROOT = Path(__file__).resolve().parents[2]
ACTIONS_PATH = ROOT / "domain_pack" / "actions.yaml"
SOP_PATH = ROOT / "domain_pack" / "sop.yaml"
GUARD_PATH = ROOT / "domain_pack" / "guardrails.yaml"


class AuthorizationDenied(Exception):
    def __init__(self, tool: str, agent: str) -> None:
        super().__init__(f"AUTHORIZATION_DENIED tool={tool} agent={agent}")
        self.tool = tool
        self.agent = agent


@dataclass
class ToolSpec:
    name: str
    schema: dict[str, Any]
    handler: Callable[..., Any]
    allowed_agents: frozenset[str]


def _load_yaml(path: Path) -> dict[str, Any]:
    with open(path, encoding="utf-8") as f:
        return yaml.safe_load(f) or {}


def list_actions() -> list[str]:
    data = _load_yaml(ACTIONS_PATH)
    raw = data.get("actions") or []
    out: list[str] = []
    for a in raw:
        out.append(a if isinstance(a, str) else str(a.get("id") or a.get("action_id")))
    return out


def _tokenize(text: str) -> list[str]:
    return re.findall(r"[a-z0-9]+", text.lower())


def search_sop(query: str, k: int = 3) -> list[dict[str, Any]]:
    docs = (_load_yaml(SOP_PATH).get("documents") or []) + (
        _load_yaml(GUARD_PATH).get("sops") or []
    )
    q = _tokenize(query)
    if not q or not docs:
        return [{"id": "SOP-ALERT", "section": "1.0", "score": 0.0}]
    df: dict[str, int] = {}
    toks = []
    for d in docs:
        t = _tokenize(str(d.get("text") or "") + " " + str(d.get("id") or ""))
        toks.append(t)
        for w in set(t):
            df[w] = df.get(w, 0) + 1
    n = len(docs)
    avgdl = sum(len(t) for t in toks) / max(1, n)
    k1, b = 1.5, 0.75
    scored = []
    for d, t in zip(docs, toks):
        score = 0.0
        dl = len(t) or 1
        tf: dict[str, int] = {}
        for w in t:
            tf[w] = tf.get(w, 0) + 1
        for w in q:
            f = tf.get(w, 0)
            if not f:
                continue
            idf = math.log(1 + (n - df.get(w, 0) + 0.5) / (df.get(w, 0) + 0.5))
            score += idf * (f * (k1 + 1)) / (f + k1 * (1 - b + b * dl / avgdl))
        scored.append({**d, "score": score})
    scored.sort(key=lambda x: -float(x.get("score") or 0))
    return scored[:k]


def query_timeseries(entity_id: str, **_: Any) -> dict[str, Any]:
    return {"entity_id": entity_id, "points": [], "ref": f"ts:{entity_id}"}


def get_causal_chain(entity_id: str, **_: Any) -> dict[str, Any]:
    from ai.rca import analyze

    dummy = {
        "A": [(0.0, 10.0), (300.0, 10.0)],
        "B": [(300.0, 10.0), (600.0, 10.0)],
        "C": [(900.0, 10.0)],
    }
    try:
        r = analyze(dummy)
    except Exception:
        r = {"primary": "unknown"}
    return {"entity_id": entity_id, "rca": r, "ref": "rca:last"}


def get_shap(entity_id: str, **_: Any) -> dict[str, Any]:
    return {"entity_id": entity_id, "shap": {}, "ref": f"shap:{entity_id}"}


def find_similar_incidents(entity_id: str, **_: Any) -> dict[str, Any]:
    return {"entity_id": entity_id, "similar": [], "ref": "incidents:similar"}


def simulate_action_effect(action_id: str, **_: Any) -> dict[str, Any]:
    return {"action_id": action_id, "effect": "ok", "ref": f"sim:{action_id}"}


def get_resource_status(entity_id: str = "", **_: Any) -> dict[str, Any]:
    return {"entity_id": entity_id, "status": "READY", "ref": f"res:{entity_id}"}


def recheck_metric(entity_id: str, **_: Any) -> dict[str, Any]:
    return {"entity_id": entity_id, "ok": True, "ref": f"recheck:{entity_id}"}


def get_sop_section(sop_id: str = "SOP-TIEU-UNG-03", **_: Any) -> dict[str, Any]:
    hits = search_sop(sop_id, k=1)
    return {"sop": hits[0] if hits else {}, "ref": f"sop:{sop_id}"}


def get_physics_rule(rule_id: str = "NO_MISTING_WHEN_RAINING", **_: Any) -> dict[str, Any]:
    return {"rule_id": rule_id, "ref": f"physics:{rule_id}"}


REGISTRY: dict[str, ToolSpec] = {}


def _reg(name: str, allowed: list[str], handler: Callable[..., Any]) -> None:
    schema: dict[str, Any] = {"name": name}
    if name == "list_available_actions":
        schema["enum"] = list_actions()
    REGISTRY[name] = ToolSpec(
        name=name,
        schema=schema,
        handler=handler,
        allowed_agents=frozenset(allowed),
    )


_reg("query_timeseries", ["AG-1"], query_timeseries)
_reg("get_causal_chain", ["AG-1"], get_causal_chain)
_reg("get_shap", ["AG-1"], get_shap)
_reg("find_similar_incidents", ["AG-1"], find_similar_incidents)
_reg("search_sop", ["AG-2"], search_sop)
_reg("list_available_actions", ["AG-2"], lambda **_: list_actions())
_reg("simulate_action_effect", ["AG-2"], simulate_action_effect)
_reg("get_resource_status", ["AG-2"], get_resource_status)
_reg("recheck_metric", ["AG-3"], recheck_metric)
_reg("get_sop_section", ["AG-3"], get_sop_section)
_reg("get_physics_rule", ["AG-3"], get_physics_rule)


def invoke(agent_id: str, tool: str, **kwargs: Any) -> Any:
    spec = REGISTRY.get(tool)
    if spec is None or agent_id not in spec.allowed_agents:
        log.warning("AUTHORIZATION_DENIED tool=%s agent=%s", tool, agent_id)
        seal_guardrail_verdicts_total.labels(verdict="DENY", rule="AUTHORIZATION_DENIED").inc()
        raise AuthorizationDenied(tool, agent_id)
    return spec.handler(**kwargs)
