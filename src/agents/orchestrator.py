"""In-memory request orchestrator — agent.* handlers, budget, traces."""

from __future__ import annotations

import time
from typing import Any, Awaitable, Callable

from agents.ag0_supervisor import Supervisor
from agents.base import TRACES, BaseAgent
from agents.budget import Budget, BudgetExceeded
from agents.ctx import CURRENT_REQUEST_ID

Handler = Callable[[dict[str, Any]], Awaitable[dict[str, Any]]]


class Orchestrator:
    def __init__(self) -> None:
        self.handlers: dict[str, Handler] = {}
        self.requests: dict[str, dict[str, Any]] = {}
        self.supervisor = Supervisor()

    def on(self, topic: str, handler: Handler) -> None:
        self.handlers[topic] = handler

    async def submit(self, text: str, request_id: str | None = None) -> dict[str, Any]:
        rid = request_id or f"req-{int(time.time() * 1000)}"
        budget = Budget()
        self.supervisor.budget = budget
        rec = {"id": rid, "text": text, "status": "RUNNING", "started_at": time.time()}
        self.requests[rid] = rec
        token = CURRENT_REQUEST_ID.set(rid)
        try:
            out = await self.supervisor.run({"task": text})
            rec["result"] = out
            rec["status"] = "PENDING_APPROVAL" if (isinstance(out, dict) and out.get("needs_approval")) else "DONE"
        except BudgetExceeded as e:
            rec["status"] = "BUDGET_EXCEEDED"
            rec["error"] = str(e)
            out = {"error": "BUDGET_EXCEEDED", "task_plan": {}, "conflicts": [], "agent_results": []}
        finally:
            CURRENT_REQUEST_ID.reset(token)
        rec["traces"] = [t for t in TRACES[-80:] if str(t.get("request_id") or "") == rid] or list(TRACES[-20:])
        try:
            from api.ws_hub import emit_event

            actions = (out.get("actions") or []) if isinstance(out, dict) else []
            for a in actions:
                if not isinstance(a, dict):
                    continue
                if a.get("approval"):
                    await emit_event("approval", {"action": a, "request_id": rid})
                typ = str(a.get("type") or a.get("kind") or "")
                if "work_order" in typ or a.get("wo") or a.get("work_order"):
                    await emit_event("work_order", {"action": a, "request_id": rid})
        except Exception:
            pass
        handler = self.handlers.get("agent.request.done")
        if handler:
            await handler(rec)
        return out


ORCH = Orchestrator()
