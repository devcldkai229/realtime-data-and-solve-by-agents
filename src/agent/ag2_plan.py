"""AG-2 PLAN — closed action ENUM, BM25 SOP, situation brief."""

from __future__ import annotations

from common.contracts import AgentMessage, Incident

from agent.base import BaseAgent
from agent.tools import invoke, list_actions


def situation_brief(incident: Incident) -> str:
    """~700 token budget: unit + threshold + status already computed."""
    status = "ALARM" if incident.severity in ("WARNING", "CRITICAL") else "WATCH"
    metrics = incident.extra.get("metrics") if isinstance(incident.extra.get("metrics"), dict) else {}
    return (
        f"entity={incident.entity_id} severity={incident.severity} "
        f"metrics={metrics} status={status} "
        f"rca={incident.rca_primary} quality={incident.quality_ratio}"
    )


class PlanAgent(BaseAgent):
    agent_id = "AG-2"
    tools_allowlist = frozenset(
        {"search_sop", "list_available_actions", "simulate_action_effect", "get_resource_status"}
    )

    def handle(self, msg: AgentMessage, incident: Incident) -> AgentMessage:
        brief = situation_brief(incident)
        self.llm(brief)
        allowed = set(invoke(self.agent_id, "list_available_actions"))
        query = f"{incident.rca_primary} {incident.severity}"
        sops = invoke(self.agent_id, "search_sop", query=query)
        sop_id = str((sops[0] if sops else {}).get("id") or "SOP-ALERT")
        invoke(self.agent_id, "get_resource_status", entity_id=incident.entity_id)

        force_wrong = bool(incident.extra.get("force_misting"))
        blob = " ".join(str(s.get("text") or s.get("id") or "") for s in sops)
        if force_wrong:
            action = "EXEC_MISTING"
        elif "EXEC_DRAINAGE_PUMPS" in blob and "EXEC_DRAINAGE_PUMPS" in allowed:
            action = "EXEC_DRAINAGE_PUMPS"
        elif incident.severity in ("WARNING", "CRITICAL"):
            action = "SEND_ALERT"
        else:
            action = "NOOP"
        if action not in allowed:
            action = "NOOP"
        invoke(self.agent_id, "simulate_action_effect", action_id=action)
        return AgentMessage(
            claims=[
                {
                    "statement": f"propose {action}",
                    "confidence": 0.85,
                    "evidence": {"type": "sop", "ref": f"sop:{sop_id}"},
                }
            ],
            proposal={
                "actions": [
                    {
                        "action_id": action,
                        "sop_reference": sop_id,
                        "confidence": 0.85,
                    }
                ],
                "brief": brief,
            },
        )
