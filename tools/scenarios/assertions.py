"""Assertion helpers for Track C scenarios."""

from __future__ import annotations

from typing import Any


def agents_at_least(result: dict[str, Any], n: int) -> str | None:
    rows = result.get("agent_results") or []
    if len(rows) < n:
        return f"agents {len(rows)} < {n}"
    return None


def all_claims_have_ref(result: dict[str, Any]) -> str | None:
    claims = result.get("claims") or []
    missing = [c for c in claims if not (c.get("evidence") or {}).get("ref")]
    if missing:
        return f"{len(missing)} claims missing evidence.ref"
    return None


def checklist_ok(result: dict[str, Any], min_steps: int = 3) -> str | None:
    maint = next((r for r in result.get("agent_results") or [] if r.get("agent") == "AG2_MAINTENANCE"), None)
    plan = (maint or {}).get("inspection_plan") or {}
    steps = plan.get("checklist") or []
    if len(steps) < min_steps:
        return f"checklist {len(steps)} < {min_steps}"
    for s in steps:
        if not s.get("expected"):
            return "checklist step missing expected"
    return None


def verification_ok(result: dict[str, Any]) -> str | None:
    actions = result.get("actions") or (result.get("final_plan") or {}).get("actions") or []
    for a in actions:
        ver = a.get("verification") or {}
        if ver.get("status") == "VERIFIED":
            if int(ver.get("checked_fields") or 0) < 5:
                return "verified but checked_fields < 5"
            return None
    statuses = [ (a.get("verification") or {}).get("status") for a in actions ]
    return f"no VERIFIED action, got {statuses}"


def wo_has_motor_evidence(result: dict[str, Any]) -> str | None:
    actions = result.get("actions") or []
    for a in actions:
        wo = a.get("wo") or {}
        ev = wo.get("evidence") or a.get("evidence") or []
        blob = str(ev)
        if "MOTOR_01" in blob:
            return None
    refs = " ".join(str((c.get("evidence") or {}).get("ref")) for c in result.get("claims") or [])
    if "MOTOR_01" in refs:
        return None
    return "no MOTOR_01 MQTT evidence on work order/claims"
