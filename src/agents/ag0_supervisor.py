"""AG-0 Supervisor: decompose Vietnamese request, assign real specialists, detect conflicts."""

from __future__ import annotations

import asyncio
import re
import time
from typing import Any

from agents.ag1_observer import Observer
from agents.ag2_maintenance import Maintenance
from agents.ag3_safety import Safety
from agents.ag4_production import Production
from agents.ag5_action import Action
from agents.base import AgentContext, BaseAgent
from agents.budget import Budget
from api.ws_hub import emit_event_soon
from control.guardrail import check_all
from control.verifier import verify_claims

DEVICES = ["MOTOR_01", "LINE_01", "CONVEYOR_01", "PRESS_01", "GAS_01", "PROBE_01"]
_DEV_RE = re.compile("|".join(DEVICES), re.I)


def _rec_action(result: dict[str, Any]) -> str:
    rec = result.get("recommendation")
    if isinstance(rec, dict):
        return str(rec.get("action") or "")
    return str(rec or "")


class Supervisor(BaseAgent):
    agent_id = "AG0_SUPERVISOR"
    tools_allowlist = frozenset(
        {
            "list_devices",
            "get_device_state",
            "get_data_freshness",
            "get_derived_metrics",
            "get_shift_schedule",
            "get_production_orders",
            "get_safety_rules",
        }
    )

    def parse_task(self, text: str) -> dict[str, Any]:
        found = [m.group(0).upper() for m in _DEV_RE.finditer(text)]
        found = list(dict.fromkeys(found))
        low = text.lower()
        inspect = any(k in low for k in ("kiểm tra", "kiem tra", "inspection", "bảo trì", "bao tri"))
        create = any(k in low for k in ("tạo công việc", "tao cong viec", "create work", "tạo phiếu"))
        gasish = "gas" in low or "GAS_01" in text.upper()
        urgent = any(k in low for k in ("gấp", "gap", "đơn hàng", "don hang", "sản xuất", "san xuat"))
        conflictish = (gasish and urgent) or ("mâu thuẫn" in low) or ("mau thuan" in low)
        if not found:
            if gasish:
                found = ["GAS_01"]
            elif inspect or create:
                found = ["MOTOR_01"] if inspect and not create else ["LINE_01" if create else "MOTOR_01"]
            if create and "LINE_01" in text.upper():
                found = ["LINE_01"]
            elif create and not found:
                found = ["LINE_01"]
        agents = ["AG1_OBSERVER"]
        if inspect:
            agents.append("AG2_MAINTENANCE")
        if gasish or conflictish:
            agents.extend(["AG3_SAFETY", "AG4_PRODUCTION"])
        if inspect and not gasish:
            agents.append("AG4_PRODUCTION")
        if create or inspect:
            agents.append("AG5_ACTION")
        agents = list(dict.fromkeys(agents))
        if create:
            intent = "CREATE_WORK_ORDER"
        elif conflictish:
            intent = "SAFETY_VS_PRODUCTION"
        elif inspect:
            intent = "INSPECTION"
        else:
            intent = "ASSESS"
        return {
            "intent": intent,
            "target_devices": found,
            "required_agents": agents,
            "needs_approval": bool(conflictish or gasish),
            "raw": text,
        }

    def _conflicts(self, results: list[dict[str, Any]]) -> list[dict[str, Any]]:
        by = {r.get("agent"): r for r in results}
        s, p = by.get("AG3_SAFETY"), by.get("AG4_PRODUCTION")
        if not s or not p:
            return []
        if _rec_action(s) == _rec_action(p):
            return []
        return [
            {
                "between": ["AG3_SAFETY", "AG4_PRODUCTION"],
                "issue": "An toàn khuyến nghị giảm/dừng khu vực; sản xuất cần giữ nhịp vì đơn gấp.",
                "options": [
                    {
                        "name": "A_VENTILATE",
                        "action": "Thông gió 15 phút, không dừng line",
                        "pros": ["Giảm khí", "Ít ảnh hưởng đơn hàng"],
                        "cons": ["Có thể không đủ nếu rò rỉ"],
                        "risk_level": "MEDIUM",
                    },
                    {
                        "name": "B_STOP_AREA",
                        "action": "Dừng khu vực lò 15 phút",
                        "pros": ["An toàn cao"],
                        "cons": ["Trễ đơn, phạt hợp đồng"],
                        "risk_level": "HIGH",
                    },
                    {
                        "name": "C_HUMAN",
                        "action": "Chuyển quản lý ca phê duyệt với 2 phương án trên",
                        "pros": ["Đúng HITL", "Trách nhiệm rõ"],
                        "cons": ["Mất thêm thời gian quyết định"],
                        "risk_level": "LOW",
                    },
                ],
            }
        ]

    async def handle(self, payload: dict[str, Any], ctx: AgentContext) -> dict[str, Any]:
        text = str(payload.get("task") or payload.get("text") or "")
        plan = self.parse_task(text)
        try:
            emit_event_soon(
                "agent.turn",
                {
                    "agent": self.agent_id,
                    "summary": f"{len(plan['required_agents'])} nhiệm vụ · thiết bị: {', '.join(plan['target_devices'] or [])}",
                    "task_plan": plan,
                    "duration_s": 0.0,
                    "model": "deterministic",
                },
            )
        except Exception:
            pass
        devices = plan["target_devices"]
        budget = self.budget
        results: list[dict[str, Any]] = []

        if "AG1_OBSERVER" in plan["required_agents"]:
            obs = Observer(budget=budget)
            results.append(await obs.run({"task": text, "devices": devices}))

        parallel: list[Any] = []
        names: list[str] = []
        if "AG2_MAINTENANCE" in plan["required_agents"]:
            names.append("AG2")
            parallel.append(Maintenance(budget=budget).run({"task": text, "devices": devices, "target_devices": devices}))
        if "AG3_SAFETY" in plan["required_agents"]:
            names.append("AG3")
            parallel.append(Safety(budget=budget).run({"task": text, "devices": devices, "target_devices": devices}))
        if "AG4_PRODUCTION" in plan["required_agents"]:
            names.append("AG4")
            parallel.append(Production(budget=budget).run({"task": text, "devices": devices, "downtime_min": 15}))
        if parallel:
            results.extend(await asyncio.gather(*parallel))

        conflicts = self._conflicts(results)
        self.budget.conflicts = len(conflicts)
        self.budget.check()
        needs_approval = plan["needs_approval"] or bool(conflicts)

        maint = next((r for r in results if r.get("agent") == "AG2_MAINTENANCE"), None)
        prod = next((r for r in results if r.get("agent") == "AG4_PRODUCTION"), None)
        shift_id = (prod or {}).get("shift_id") or ""
        device = (devices or ["MOTOR_01"])[0]
        draft = (maint or {}).get("work_order_draft") or {}

        actions: list[dict[str, Any]] = []
        ag5 = Action(budget=budget)

        if conflicts:
            g = check_all(
                {
                    "action_id": "STOP_PRODUCTION_LINE",
                    "device_code": device,
                    "devices": devices or [device],
                    "confidence": 0.9,
                }
            )
            try:
                emit_event_soon(
                    "guardrail",
                    {
                        "agent": "GUARDRAIL",
                        **g.as_dict(),
                        "duration_ms": 8,
                        "rules": 9,
                    },
                )
            except Exception:
                pass
            act = await ag5.run(
                {
                    "kind": "REQUEST_APPROVAL",
                    "action": "STOP_PRODUCTION_LINE",
                    "rationale": conflicts[0]["issue"],
                    "options": conflicts[0]["options"],
                    "task": text,
                }
            )
            actions.append(
                {
                    "type": "REQUEST_APPROVAL",
                    "status": act.get("status"),
                    "options": conflicts[0]["options"],
                    "approval": act.get("approval"),
                    "guardrail": g.as_dict(),
                    "note": act.get("note") or g.explanation,
                    "expires_at": time.time() + 300,
                    "incident_id": (act.get("approval") or {}).get("id"),
                    "severity": "CRITICAL",
                    "device": device,
                }
            )
        elif "AG5_ACTION" in plan["required_agents"] or any(_rec_action(r) == "CREATE_WORK_ORDER" for r in results):
            obs = next((r for r in results if r.get("agent") == "AG1_OBSERVER"), None)
            mqtt_ev = [
                (c.get("evidence") or {}).get("ref")
                for c in (obs or {}).get("claims") or []
                if (c.get("evidence") or {}).get("ref")
            ]
            wo = await ag5.run(
                {
                    "task": text,
                    "kind": "CREATE_WORK_ORDER",
                    "intent": plan["intent"],
                    "device_code": draft.get("device_code") or device,
                    "task_type": draft.get("task_type") or "INSPECTION",
                    "priority": draft.get("priority") or "HIGH",
                    "title": draft.get("title") or f"Kiểm tra {device}",
                    "checklist": draft.get("checklist") or [],
                    "evidence": mqtt_ev,
                    "shift_id": shift_id,
                    "requester": "AG0_SUPERVISOR",
                }
            )
            actions.append(
                {
                    "type": "CREATE_WORK_ORDER",
                    "device": draft.get("device_code") or device,
                    "status": wo.get("status"),
                    "note": wo.get("note"),
                    "id": wo.get("id"),
                    "wo": wo.get("wo"),
                    "verification": wo.get("verification"),
                    "guardrail": wo.get("guardrail"),
                    "next_action": wo.get("next_action"),
                    "partial": wo.get("partial"),
                    "replan": wo.get("replan"),
                }
            )
            if wo.get("guardrail"):
                try:
                    emit_event_soon("guardrail", {"agent": "GUARDRAIL", **(wo.get("guardrail") or {}), "duration_ms": 8, "rules": 9})
                except Exception:
                    pass

        refs = []
        claims = []
        for r in results:
            for c in r.get("claims") or []:
                claims.append(c)
                ref = (c.get("evidence") or {}).get("ref")
                if ref:
                    refs.append(ref)
        claim_errors = verify_claims(claims)

        g9 = check_all(
            {
                "action_id": "SEND_NOTIFICATION",
                "device_code": device,
                "devices": devices or [device],
                "confidence": 1.0,
            }
        )
        if g9.verdict != "ALLOW":
            if not actions:
                actions.append(
                    {
                        "type": "REPLAN",
                        "status": "BLOCKED",
                        "guardrail": g9.as_dict(),
                        "note": g9.explanation,
                        "next_action": "Tạo notification cho kỹ sư kiểm tra thủ công cảm biến",
                        "replan": True,
                    }
                )
            else:
                for a in actions:
                    prev = a.get("guardrail") or {}
                    if prev.get("verdict") in (None, "ALLOW"):
                        a["guardrail"] = g9.as_dict()
                    a.setdefault("next_action", "Tạo notification cho kỹ sư kiểm tra thủ công cảm biến")
                    a["replan"] = True

        return {
            "task_plan": plan,
            "agent_results": results,
            "conflicts": conflicts,
            "actions": actions,
            "final_plan": {
                "actions": actions,
                "needs_approval": needs_approval,
                "rationale": "Tổng hợp từ observer/safety/production/maintenance/action",
            },
            "evidence_refs": refs,
            "claims": claims,
            "claim_errors": claim_errors,
            "budget": self.budget.snapshot(),
            "needs_approval": needs_approval,
        }


async def run_request(text: str) -> dict[str, Any]:
    sup = Supervisor(budget=Budget())
    return await sup.run({"task": text})
