"""AG-4 Production: shift, urgent orders, downtime cost."""

from __future__ import annotations

from typing import Any

from agents.base import AgentContext, BaseAgent
from agents.tools import call


class Production(BaseAgent):
    agent_id = "AG4_PRODUCTION"
    tools_allowlist = frozenset(
        {
            "get_shift_schedule",
            "get_production_orders",
            "estimate_downtime_cost",
        }
    )

    async def handle(self, payload: dict[str, Any], ctx: AgentContext) -> dict[str, Any]:
        downtime = float(payload.get("downtime_min") or 15.0)
        shifts = await call("get_shift_schedule", self.agent_id, {})
        orders = await call("get_production_orders", self.agent_id, {})
        cost = await call("estimate_downtime_cost", self.agent_id, {"downtime_min": downtime})
        lst = orders.get("orders") or []
        urgent = [o for o in lst if isinstance(o, dict) and int(o.get("urgent") or 0)]
        affected = cost.get("affected_orders") or [o.get("code") or o.get("id") for o in urgent]
        est_cost = cost.get("estimated_cost_vnd")
        impact = "HIGH" if urgent else "LOW"
        rec_action = "KEEP_RUNNING" if urgent else "PAUSE_OK"
        claims = [
            {
                "statement": f"{len(urgent)} đơn gấp",
                "evidence": {"type": "production_orders", "ref": orders.get("ref") or "orders:0"},
            },
            {
                "statement": f"Chi phí dừng {downtime} phút = {est_cost} VND",
                "evidence": {"type": "cost", "ref": cost.get("ref") or f"cost:{int(downtime)}"},
            },
            {
                "statement": "Lịch ca hiện tại",
                "evidence": {"type": "shift", "ref": shifts.get("ref") or "shift:0"},
            },
        ]
        shift_id = ""
        for s in shifts.get("shifts") or []:
            if isinstance(s, dict) and s.get("id"):
                shift_id = str(s.get("id"))
                break
        return {
            "agent": self.agent_id,
            "impact_level": impact,
            "affected_orders": affected,
            "estimated_downtime_min": downtime,
            "estimated_cost_vnd": est_cost,
            "shift_id": shift_id,
            "recommendation": {
                "action": rec_action,
                "rationale": "Giữ nhịp vì đơn gấp" if urgent else "Có thể tạm dừng kiểm tra",
            },
            "summary": f"{len(urgent)} đơn gấp; downtime {downtime} phút; cost={est_cost}",
            "claims": claims,
        }
