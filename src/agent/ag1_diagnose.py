"""AG-1 DIAGNOSE — read-only tools, ranked hypotheses + evidence refs."""

from __future__ import annotations

from common.contracts import AgentMessage, Incident

from agent.base import BaseAgent
from agent.tools import invoke


class DiagnoseAgent(BaseAgent):
    agent_id = "AG-1"
    tools_allowlist = frozenset(
        {"query_timeseries", "get_causal_chain", "get_shap", "find_similar_incidents"}
    )

    def handle(self, msg: AgentMessage, incident: Incident) -> AgentMessage:
        ts = invoke(self.agent_id, "query_timeseries", entity_id=incident.entity_id)
        rca = invoke(self.agent_id, "get_causal_chain", entity_id=incident.entity_id)
        shap = invoke(self.agent_id, "get_shap", entity_id=incident.entity_id)
        sim = invoke(self.agent_id, "find_similar_incidents", entity_id=incident.entity_id)
        primary = incident.rca_primary or str((rca.get("rca") or {}).get("primary") or "unknown")
        claims = [
            {
                "statement": f"primary hypothesis {primary}",
                "confidence": max(0.5, float(incident.rca_confidence)),
                "evidence": {"type": "rca", "ref": str(rca.get("ref") or "rca:last")},
            },
            {
                "statement": "timeseries inspected",
                "confidence": 0.8,
                "evidence": {"type": "ts", "ref": str(ts.get("ref") or "ts:na")},
            },
            {
                "statement": "shap available",
                "confidence": 0.6,
                "evidence": {"type": "shap", "ref": str(shap.get("ref") or "shap:na")},
            },
            {
                "statement": "similar incidents queried",
                "confidence": 0.5,
                "evidence": {"type": "hist", "ref": str(sim.get("ref") or "incidents:similar")},
            },
        ]
        return AgentMessage(
            claims=claims,
            proposal={"hypotheses": [{"id": primary, "rank": 1}]},
        )
