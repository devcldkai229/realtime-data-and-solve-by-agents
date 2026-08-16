"""AG-4 DQ/REPORT. Suggests registry patches; never applies them."""

from __future__ import annotations

from typing import Any

from common.contracts import AgentMessage, Incident

from agent.base import BaseAgent


class AnalystAgent(BaseAgent):
    agent_id = "AG-4"

    def handle(self, msg: AgentMessage, incident: Incident) -> AgentMessage:
        mode = str(incident.extra.get("mode") or msg.proposal.get("mode") or "DQ")
        if mode == "REPORT":
            return AgentMessage(
                claims=[
                    {
                        "statement": f"post-incident review {incident.incident_id}",
                        "confidence": 0.8,
                        "evidence": {"type": "incident", "ref": f"inc:{incident.incident_id}"},
                    }
                ],
                proposal={"mode": "REPORT", "summary": "review"},
            )
        dq: dict[str, Any] = incident.extra.get("dq") or msg.proposal.get("dq") or {}
        patch = {
            "op": "suggest_mapping_patch",
            "reason": "schema or drift",
            "apply": False,
        }
        return AgentMessage(
            claims=[
                {
                    "statement": f"dq escalate psi={dq.get('psi')}",
                    "confidence": 0.75,
                    "evidence": {"type": "dq", "ref": "dq:event"},
                }
            ],
            proposal={"mode": "DQ", "patch": patch, "apply": False},
        )
