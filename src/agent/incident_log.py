"""Shared incident cards for API + mesh consumer."""

from __future__ import annotations

from typing import Any

from common.contracts import Decision, Incident

from agent.base import last_traces

LOG: dict[str, dict[str, Any]] = {}


def record(incident: Incident, decision: Decision) -> dict[str, Any]:
    turns = []
    for t in last_traces(30):
        out = t.get("out") or {}
        iid = out.get("incident_id") or ""
        if iid and iid != incident.incident_id:
            continue
        turns.append(
            {
                "agent": t.get("agent") or out.get("from_agent"),
                "model": out.get("model"),
                "tools": list((out.get("proposal") or {}).keys())[:6],
                "budget": out.get("budget_used") or {},
                "flags": out.get("flags") or [],
            }
        )
    row = {
        "id": incident.incident_id,
        "incident_id": incident.incident_id,
        "entity_id": incident.entity_id,
        "severity": incident.severity,
        "engine": decision.engine,
        "actions": decision.actions,
        "depth": (decision.extra or {}).get("depth"),
        "evidence": {
            "rca_primary": incident.rca_primary or incident.event_type,
            "refs": ["rca:last", f"inc:{incident.incident_id}"],
            "explanation": f"correlated {incident.event_type} on {incident.entity_id}",
        },
        "agent_trace": {
            "turns": turns or [{"agent": "ROUTER", "detail": (decision.extra or {}).get("depth")}],
            "budget": {},
            "depth": (decision.extra or {}).get("depth"),
        },
    }
    LOG[incident.incident_id] = row
    return row


def list_logged() -> list[dict[str, Any]]:
    return list(LOG.values())


def get_logged(iid: str) -> dict[str, Any] | None:
    return LOG.get(iid)
