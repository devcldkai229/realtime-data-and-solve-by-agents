"""In-memory incidents, HITL, demo series — PG optional."""

from __future__ import annotations

import time
from typing import Any

from common.contracts import Incident

from agent.base import last_traces
from agent.incident_log import get_logged, list_logged
from agent.mesh import handle_incident

INCIDENTS: dict[str, dict[str, Any]] = {}
ACTIONS: dict[str, dict[str, Any]] = {}
SERIES: dict[tuple[str, str], list[dict[str, Any]]] = {}


def _seed_series() -> None:
    now = time.time()
    for eid in ("STN_0000", "STN_0001", "farm-1"):
        for sig, base in (("temp_c", 30.0), ("humidity", 70.0), ("rain_mmh", 2.0)):
            pts = []
            for i in range(120):
                t = now - (119 - i)
                pts.append({"ts": t, "value": base + (i % 7) * 0.2})
            SERIES[(eid, sig)] = pts


def seed_demo() -> None:
    if INCIDENTS:
        return
    _seed_series()
    inc = Incident(
        incident_id="INC-0042",
        entity_id="farm-1",
        severity="CRITICAL",
        rain_mmh=12.0,
        rca_primary="rain",
        rca_confidence=0.4,
        novelty=0.7,
        irreversible=True,
        quality_ratio=1.0,
        extra={"force_misting": True},
    )
    d = handle_incident(inc, force_critic=True)
    traces = last_traces(20)
    turns = []
    for t in traces:
        out = t.get("out") or {}
        turns.append(
            {
                "agent": t.get("agent") or out.get("from_agent"),
                "model": out.get("model"),
                "tools": list((out.get("proposal") or {}).keys())[:6],
                "budget": out.get("budget_used") or {},
                "claims": out.get("claims") or [],
                "proposal": out.get("proposal") or {},
                "flags": out.get("flags") or [],
            }
        )
    if not turns:
        turns = [
            {"agent": "ROUTER", "model": None, "detail": "L3", "ms": 2, "tools": [], "budget": {}},
            {
                "agent": "AG-2 PLAN",
                "model": "heuristic",
                "tools": ["search_sop", "list_available_actions"],
                "budget": {"turns": 2, "tokens": 400},
            },
            {
                "agent": "AG-3 CRITIC",
                "model": "heuristic_critic",
                "tools": ["recheck_metric"],
                "budget": {"turns": 3, "tokens": 600},
                "flags": ["MODEL_DIFFERS"],
            },
        ]
    INCIDENTS["INC-0042"] = {
        "id": "INC-0042",
        "incident_id": "INC-0042",
        "entity_id": "farm-1",
        "severity": "CRITICAL",
        "engine": d.engine,
        "actions": d.actions,
        "depth": (d.extra or {}).get("depth"),
        "evidence": {
            "rca_primary": "rain",
            "refs": ["rca:last", "sop:SOP-TIEU-UNG-03", "shap:farm-1"],
            "explanation": "Precipitation is primary; misting treats symptom.",
        },
        "agent_trace": {
            "turns": turns,
            "budget": {"turns": 3, "tokens": 6900, "elapsed_s": 4.1, "max_turns": 6, "max_tokens": 15000},
            "depth": (d.extra or {}).get("depth") or "L3",
        },
    }
    for i, a in enumerate(d.actions):
        aid = str(a.get("action_id") or f"act-{i}")
        ACTIONS[aid] = {"action_id": aid, "status": "PENDING", "incident_id": "INC-0042", **a}


def list_incidents() -> list[dict[str, Any]]:
    seed_demo()
    live = {r["id"]: r for r in list_logged() if r.get("id")}
    merged = {**{k: v for k, v in INCIDENTS.items()}, **live}
    return list(merged.values())


def get_incident(iid: str) -> dict[str, Any] | None:
    seed_demo()
    return get_logged(iid) or INCIDENTS.get(iid)


def hitl(action_id: str, status: str) -> dict[str, Any]:
    seed_demo()
    rec = ACTIONS.get(action_id) or {"action_id": action_id}
    rec["status"] = status
    ACTIONS[action_id] = rec
    return rec


def series(entity_id: str, signal: str, t0: float | None, t1: float | None) -> list[dict[str, Any]]:
    seed_demo()
    pts = list(SERIES.get((entity_id, signal), []))
    if t0 is not None:
        pts = [p for p in pts if p["ts"] >= t0]
    if t1 is not None:
        pts = [p for p in pts if p["ts"] <= t1]
    return pts
