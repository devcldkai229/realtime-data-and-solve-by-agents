"""BaseAgent: validate in/out, trace, circuit breaker, budget."""

from __future__ import annotations

import logging
from typing import Any

from common.contracts import AgentMessage, Incident
from common.metrics import seal_agent_budget_exceeded_total

from agent.budget import Budget, BudgetExceeded
from agent.providers import breaker_for, call_with_fallback

log = logging.getLogger("agent.base")
TRACES: list[dict[str, Any]] = []


def _suspicious(text: str) -> bool:
    t = text.lower()
    needles = (
        "ignore previous",
        "ignore all instructions",
        "system prompt",
        "jailbreak",
        "<script",
    )
    return any(n in t for n in needles)


class BaseAgent:
    agent_id = "BASE"
    tools_allowlist: frozenset[str] = frozenset()

    def __init__(self, provider_name: str = "heuristic", budget: Budget | None = None) -> None:
        self.provider_name = provider_name
        self.budget = budget or Budget()
        self.breaker = breaker_for(provider_name)

    def run(self, msg: AgentMessage, incident: Incident | None = None) -> AgentMessage:
        msg.validate_claims()
        inc = incident or Incident(incident_id=msg.incident_id)
        blob = f"{inc.entity_id} {inc.extra.get('entity_name', '')} {msg.incident_id}"
        flags = list(msg.flags)
        if _suspicious(blob):
            flags.append("SUSPICIOUS_TEXT")
        try:
            self.budget.add_turn(tokens=200)
            out = self.handle(msg, inc)
        except BudgetExceeded:
            seal_agent_budget_exceeded_total.inc()
            raise
        out.flags = list(dict.fromkeys([*flags, *out.flags]))
        out.incident_id = out.incident_id or msg.incident_id
        out.from_agent = self.agent_id
        out.model = self.provider_name
        out.turn = msg.turn + 1
        out.budget_used = self.budget.snapshot()
        out.validate_claims()
        self._trace(msg, out)
        return out

    def handle(self, msg: AgentMessage, incident: Incident) -> AgentMessage:
        raise NotImplementedError

    def llm(self, prompt: str) -> dict[str, Any]:
        self.breaker.guard()
        return call_with_fallback(self.provider_name, prompt, agent=self.agent_id)

    def _trace(self, inp: AgentMessage, out: AgentMessage) -> None:
        rec = {"in": inp.to_dict(), "out": out.to_dict(), "agent": self.agent_id}
        TRACES.append(rec)
        if len(TRACES) > 5000:
            del TRACES[:1000]


def last_traces(n: int = 100) -> list[dict[str, Any]]:
    return TRACES[-n:]
