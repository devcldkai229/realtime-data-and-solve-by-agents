"""AG-3 CRITIC — APPROVE/REJECT only; must use a different provider than AG-2."""

from __future__ import annotations

from common.contracts import AgentMessage, Incident
from common.metrics import seal_critic_rejections_total

from agent.base import BaseAgent
from agent.tools import invoke


class CriticAgent(BaseAgent):
    agent_id = "AG-3"
    tools_allowlist = frozenset({"recheck_metric", "get_sop_section", "get_physics_rule"})

    def handle(self, msg: AgentMessage, incident: Incident) -> AgentMessage:
        invoke(self.agent_id, "recheck_metric", entity_id=incident.entity_id)
        invoke(self.agent_id, "get_sop_section", sop_id="SOP-TIEU-UNG-03")
        invoke(self.agent_id, "get_physics_rule", rule_id="NO_MISTING_WHEN_RAINING")
        actions = list((msg.proposal or {}).get("actions") or [])
        rejected: list[str] = []
        reasons: list[str] = []
        for a in actions:
            aid = str(a.get("action_id") or "")
            # Catch reasoning error: action treats symptom, not RCA primary
            if aid == "EXEC_MISTING" and incident.rca_primary in ("rain", "flood", "A"):
                rejected.append(aid)
                reasons.append("action treats symptom; RCA primary is precipitation")
            elif aid == "EXEC_DRAINAGE_PUMPS" and incident.rca_primary in ("humidity", "heat"):
                rejected.append(aid)
                reasons.append("drainage does not match heat/humidity primary")
        verdict = "REJECT" if rejected else "APPROVE"
        if verdict == "REJECT":
            seal_critic_rejections_total.inc()
        return AgentMessage(
            claims=[
                {
                    "statement": f"critic {verdict}",
                    "confidence": 0.9,
                    "evidence": {"type": "sop", "ref": "sop:SOP-TIEU-UNG-03"},
                }
            ],
            proposal={
                "verdict": verdict,
                "rejected_actions": rejected,
                "reasons": reasons,
                "actions": actions,
            },
        )
