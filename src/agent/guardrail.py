"""Eight deterministic guardrail rules (§5.6). Absolute veto."""

from __future__ import annotations

import logging
import re
import time
from pathlib import Path
from typing import Any

import yaml

from common.config import settings
from common.contracts import Incident
from common.metrics import seal_guardrail_verdicts_total

from agent.tools import list_actions

log = logging.getLogger("agent.guardrail")
ROOT = Path(__file__).resolve().parents[2]
PATH = ROOT / "domain_pack" / "guardrails.yaml"

_RATE: dict[tuple[str, str], list[float]] = {}
_RUNNING: dict[str, set[str]] = {}
_WHEN = re.compile(r"(\w+)\s*([<>]=?)\s*([\d.]+)")


def load_physics() -> list[dict[str, Any]]:
    with open(PATH, encoding="utf-8") as f:
        return list((yaml.safe_load(f) or {}).get("rules") or [])


def _metric(incident: Incident, key: str) -> float:
    extra = incident.extra or {}
    metrics = extra.get("metrics") if isinstance(extra.get("metrics"), dict) else extra
    if isinstance(metrics, dict) and key in metrics:
        try:
            return float(metrics[key])
        except (TypeError, ValueError):
            log.warning("guardrail metric %s not numeric", key)
    return float(getattr(incident, key, 0.0) or 0.0)


def _when_holds(when: str, incident: Incident) -> bool:
    m = _WHEN.match(when.strip())
    if not m:
        return False
    key, op, raw = m.group(1), m.group(2), float(m.group(3))
    val = _metric(incident, key)
    if op == ">":
        return val > raw
    if op == ">=":
        return val >= raw
    if op == "<":
        return val < raw
    if op == "<=":
        return val <= raw
    return False


def check_action(action_id: str, incident: Incident, confidence: float = 1.0) -> dict[str, Any]:
    """Return {verdict, rule, explanation}."""
    allowed = set(list_actions())
    if action_id not in allowed:
        return _v("VETO", "R1", f"{action_id} not in allowlist")

    for rule in load_physics():
        rid = str(rule.get("id") or "R2")
        if str(rule.get("action_id")) != action_id:
            continue
        when = str(rule.get("when") or "")
        if when and _when_holds(when, incident):
            return _v(str(rule.get("verdict") or "VETO"), rid, f"{rid}: {when}")

    running = _RUNNING.get(incident.entity_id, set())
    conflicts = {("EXEC_MISTING", "EXEC_DRAINAGE_PUMPS"), ("EXEC_DRAINAGE_PUMPS", "EXEC_MISTING")}
    for other in running:
        if (action_id, other) in conflicts:
            return _v("VETO", "R3", "conflicts with running action")

    key = (incident.entity_id, action_id)
    now = time.time()
    hits = [t for t in _RATE.get(key, []) if now - t < 600]
    if len(hits) >= 2:
        return _v("VETO", "R4", "rate limit 2/10min")
    hits.append(now)
    _RATE[key] = hits

    if incident.irreversible:
        return _v("REQUIRE_HUMAN", "R5", "irreversible")
    if confidence < 0.7:
        return _v("REQUIRE_HUMAN", "R6", "low confidence")
    if incident.quality_ratio < 0.8:
        return _v("VETO", "R7", "low data quality")
    if settings.GLOBAL_AUTOMATION_DISABLED:
        return _v("REQUIRE_HUMAN", "R8", "kill switch")
    return _v("ALLOW", "OK", "ok")


def apply_guardrails(actions: list[dict[str, Any]], incident: Incident) -> list[dict[str, Any]]:
    out = []
    for a in actions:
        aid = str(a.get("action_id") or a.get("id") or "")
        conf = float(a.get("confidence", 1.0))
        g = check_action(aid, incident, confidence=conf)
        out.append({**a, "action_id": aid, "guardrail": g})
    return out


def _v(verdict: str, rule: str, explanation: str) -> dict[str, Any]:
    seal_guardrail_verdicts_total.labels(verdict=verdict, rule=rule).inc()
    return {"verdict": verdict, "rule": rule, "explanation": explanation}
