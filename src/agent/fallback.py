"""Pure-Python SOP tree. engine=HEURISTIC_FALLBACK. No network."""

from __future__ import annotations

from common.contracts import Decision, Incident

from agent.tools import list_actions, search_sop


def decide(incident: Incident) -> Decision:
    query = f"{incident.severity} {incident.rca_primary} {incident.event_type}"
    hits = search_sop(query, k=3)
    allowed = list_actions()
    action = "NOOP"
    sop = "SOP-ALERT"
    blob = " ".join(str(h.get("text") or h.get("id") or "") for h in hits)
    for aid in allowed:
        if aid in ("NOOP", "SEND_ALERT"):
            continue
        if aid in blob:
            action = aid
            sop = str((hits[0] if hits else {}).get("id") or sop)
            break
    if action == "NOOP" and incident.severity in ("WARNING", "CRITICAL"):
        action = "SEND_ALERT" if "SEND_ALERT" in allowed else action
        sop = str((hits[0] if hits else {}).get("id") or sop)
    ref = str((hits[0] if hits else {}).get("id") or sop)
    return Decision(
        incident_id=incident.incident_id,
        engine="HEURISTIC_FALLBACK",
        actions=[{"action_id": action, "sop_reference": ref, "confidence": 0.9}],
        extra={"depth": "L0"},
    )
