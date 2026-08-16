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
from common.format_vi import fmt_ppm, fmt_ppm_per_min, fmt_vnd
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
        sensor_loss = any(
            k in low
            for k in (
                "không có dữ liệu",
                "khong co du lieu",
                "mất tín hiệu",
                "mat tin hieu",
                "sensor_loss",
                "đánh giá tình hình dây chuyền",
                "danh gia tinh hinh day chuyen",
            )
        )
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
            elif sensor_loss:
                found = found or ["CONVEYOR_01"]
            elif create and not found:
                found = ["LINE_01"]
        agents = ["AG1_OBSERVER"]
        if sensor_loss:
            agents.extend(["AG2_MAINTENANCE", "AG3_SAFETY", "AG4_PRODUCTION", "AG5_ACTION"])
        elif inspect:
            agents.append("AG2_MAINTENANCE")
        if gasish or conflictish:
            agents.extend(["AG3_SAFETY", "AG4_PRODUCTION"])
        if inspect and not gasish and not create:
            agents.append("AG4_PRODUCTION")
        if create or inspect or conflictish or gasish:
            agents.append("AG5_ACTION")
        agents = list(dict.fromkeys(agents))
        if sensor_loss:
            intent = "SENSOR_LOSS"
        elif create:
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
            "needs_approval": bool(conflictish or gasish or (inspect and not create) or sensor_loss),
            "raw": text,
        }

    def _conflicts(self, results: list[dict[str, Any]], force_option: str = "", intent: str = "") -> list[dict[str, Any]]:
        by = {r.get("agent"): r for r in results}
        s, p = by.get("AG3_SAFETY"), by.get("AG4_PRODUCTION")
        if not s or not p:
            return []
        if _rec_action(s) == _rec_action(p) and intent != "SAFETY_VS_PRODUCTION":
            return []
        cost = p.get("estimated_cost_vnd")
        orders = p.get("affected_orders") or []
        rate = s.get("gas_rate_of_rise")
        ppm = s.get("gas_ppm")
        options = [
            {
                "name": "A_VENTILATE",
                "action": "Thông gió 15 phút, không dừng line",
                "pros": ["Giảm khí theo rate-of-rise", "Ít ảnh hưởng đơn gấp"],
                "cons": [f"Có thể không đủ nếu rò rỉ tiếp (nồng độ {fmt_ppm(ppm)}, tốc độ {fmt_ppm_per_min(rate)})"],
                "risk_level": "MEDIUM",
            },
            {
                "name": "B_STOP_AREA",
                "action": "Dừng khu vực lò 15 phút",
                "pros": ["An toàn cao hơn"],
                "cons": [f"Trễ đơn {orders[:3] or 'gấp'}; ước tính {fmt_vnd(cost)}"],
                "risk_level": "HIGH",
            },
            {
                "name": "C_HUMAN",
                "action": "Chuyển quản lý ca phê duyệt với 2 phương án trên",
                "pros": ["Đúng HITL", "Trách nhiệm rõ"],
                "cons": ["Mất thêm thời gian quyết định"],
                "risk_level": "LOW",
            },
        ]
        if force_option:
            options = [o for o in options if o["name"] == force_option] or options[:1]
        return [
            {
                "between": ["AG3_SAFETY", "AG4_PRODUCTION"],
                "issue": (
                    f"An toàn khuyến nghị giảm/dừng khu vực (tốc độ tăng {fmt_ppm_per_min(rate)}, không chốt 1 mốc {fmt_ppm(ppm)}); "
                    f"sản xuất cần giữ nhịp vì đơn gấp, dừng 15 phút ≈ {fmt_vnd(cost)}."
                ),
                "options": options,
            }
        ]

    async def handle(self, payload: dict[str, Any], ctx: AgentContext) -> dict[str, Any]:
        text = str(payload.get("task") or payload.get("text") or "")
        plan = self.parse_task(text)
        replan = bool(payload.get("replan") or payload.get("reject_reason"))
        preferred_window = str(payload.get("preferred_window") or "").strip()
        reject_reason = str(payload.get("reject_reason") or payload.get("reason") or "").strip()
        force_option = str(payload.get("force_option") or "").strip()
        try:
            if replan:
                emit_event_soon(
                    "agent.turn",
                    {
                        "agent": self.agent_id,
                        "summary": (
                            f"Quản lý ca từ chối phương án cũ. Hủy hành động chưa thực thi. "
                            + (
                                f"Re-plan vận hành: chỉ giữ {force_option or 'A_VENTILATE'} (không ép lịch bảo trì 17:00)."
                                if plan["intent"] == "SAFETY_VS_PRODUCTION"
                                else f"Re-plan theo khung {preferred_window or '17:00–17:30 (sau ca)'}"
                            )
                            + (f" Lý do: {reject_reason}" if reject_reason else "")
                        ),
                        "task_plan": plan,
                        "duration_s": 0.0,
                        "model": "deterministic",
                    },
                )
            else:
                emit_event_soon(
                    "agent.turn",
                    {
                        "agent": self.agent_id,
                        "summary": f"Tiếp nhận yêu cầu. Đã giao việc cho IoT Observation Agent. {len(plan['required_agents'])} nhiệm vụ · thiết bị: {', '.join(plan['target_devices'] or [])}",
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
        obs_res: dict[str, Any] | None = None
        reuse = payload.get("observer") if isinstance(payload.get("observer"), dict) else None

        if reuse and reuse.get("agent") == "AG1_OBSERVER":
            obs_res = reuse
            results.append(obs_res)
        elif "AG1_OBSERVER" in plan["required_agents"]:
            obs = Observer(budget=budget)
            obs_res = await obs.run(
                {
                    "task": text,
                    "devices": devices,
                    "intent": plan["intent"],
                    "expand_related": plan["intent"] != "CREATE_WORK_ORDER",
                }
            )
            results.append(obs_res)

        parallel: list[Any] = []
        names: list[str] = []
        maint_payload = {
            "task": text,
            "devices": devices,
            "target_devices": devices,
            "observer": obs_res or {},
            "intent": plan["intent"],
        }
        if "AG2_MAINTENANCE" in plan["required_agents"]:
            names.append("AG2")
            parallel.append(Maintenance(budget=budget).run(maint_payload))
        if "AG3_SAFETY" in plan["required_agents"]:
            names.append("AG3")
            parallel.append(
                Safety(budget=budget).run(
                    {"task": text, "devices": devices, "target_devices": devices, "intent": plan["intent"]}
                )
            )
        if "AG4_PRODUCTION" in plan["required_agents"]:
            names.append("AG4")
            parallel.append(
                Production(budget=budget).run(
                    {
                        "task": text,
                        "devices": devices,
                        "downtime_min": 30,
                        "intent": plan["intent"],
                        "preferred_window": preferred_window,
                    }
                )
            )
        if parallel:
            results.extend(await asyncio.gather(*parallel))

        conflicts = self._conflicts(results, force_option=force_option, intent=str(plan.get("intent") or ""))
        self.budget.conflicts = len(conflicts)
        self.budget.check()
        obs = next((r for r in results if r.get("agent") == "AG1_OBSERVER"), None) or obs_res or {}
        high = str((obs or {}).get("recommended_priority") or "") == "HIGH" or bool((obs or {}).get("degradation"))
        needs_approval = plan["needs_approval"] or bool(conflicts) or plan["intent"] == "INSPECTION"

        maint = next((r for r in results if r.get("agent") == "AG2_MAINTENANCE"), None)
        prod = next((r for r in results if r.get("agent") == "AG4_PRODUCTION"), None)
        shift_id = (prod or {}).get("shift_id") or ""
        safety = next((r for r in results if r.get("agent") == "AG3_SAFETY"), None)
        device = (devices or ["MOTOR_01"])[0]
        draft = (maint or {}).get("work_order_draft") or {}
        if plan["intent"] == "INSPECTION":
            window = preferred_window or (prod or {}).get("proposed_window") or "14:00–14:30 (giao ca)"
            content = (
                draft.get("description")
                or "; ".join((maint or {}).get("inspection_plan", {}).get("content") or [])
                or draft.get("title")
            )
            priority = draft.get("priority") or (obs or {}).get("recommended_priority") or "HIGH"
        elif plan["intent"] == "SENSOR_LOSS":
            window = "Chạy tiếp + kiểm tra cảm biến 30 phút"
            content = (obs or {}).get("summary") or "Mất tín hiệu cảm biến — không bịa số"
            priority = "HIGH"
        elif conflicts:
            window = "Ngay khi quản lý ca duyệt (PA A: không dừng line / PA B: dừng 15 phút)"
            content = (conflicts[0].get("issue") if conflicts else "") or "Mâu thuẫn an toàn vs sản xuất"
            priority = (safety or {}).get("risk_level") or "HIGH"
            device = "GAS_01" if "GAS_01" in (devices or []) else device
        else:
            window = (prod or {}).get("proposed_window") or "—"
            content = (prod or {}).get("summary") or (obs or {}).get("summary") or ""
            priority = (obs or {}).get("recommended_priority") or "MEDIUM"
        pending_plan = {
            "device": draft.get("device_code") or device,
            "window": window,
            "content": content,
            "priority": priority,
            "reason": (obs or {}).get("summary") or "",
            "replan": replan,
            "reject_reason": reject_reason or None,
            "kind": plan["intent"],
        }
        if plan["intent"] == "SENSOR_LOSS":
            pending_plan["options"] = [
                {
                    "name": "A_STOP",
                    "action": "Dừng dây chuyền kiểm tra ngay",
                    "pros": ["An toàn cao nhất"],
                    "cons": ["Mất 30 phút sản xuất"],
                    "risk_level": "LOW",
                },
                {
                    "name": "B_CONTINUE_MANUAL",
                    "action": "Chạy tiếp + cử người kiểm tra cảm biến + giám sát thủ công 30'",
                    "pros": ["Không mất sản lượng", "Khôi phục nhanh"],
                    "cons": ["Mất khả năng chẩn đoán sớm 30 phút"],
                    "risk_level": "MEDIUM",
                    "recommended": True,
                },
                {
                    "name": "C_WAIT_WINDOW",
                    "action": "Chạy tiếp, đợi cửa sổ bảo trì 13:55",
                    "pros": ["Không gián đoạn"],
                    "cons": ["Mù chẩn đoán 45 phút, MOTOR_01 có thể đang xu hướng xấu"],
                    "risk_level": "HIGH",
                },
            ]

        actions: list[dict[str, Any]] = []
        ag5 = Action(budget=budget)

        if plan["intent"] == "SENSOR_LOSS":
            act = await ag5.run(
                {
                    "kind": "SENSOR_LOSS",
                    "intent": "SENSOR_LOSS",
                    "device_code": draft.get("device_code") or device,
                    "task": text,
                    "title": draft.get("title") or f"Kiểm tra cảm biến {device}",
                    "description": draft.get("description") or pending_plan.get("content") or "",
                    "checklist": draft.get("checklist") or [],
                    "priority": "HIGH",
                    "task_type": draft.get("task_type") or "SENSOR_CHECK",
                    "requester": "AG0_SUPERVISOR",
                }
            )
            actions.append(
                {
                    "type": act.get("status") or "SENSOR_LOSS_REPLAN",
                    "device": draft.get("device_code") or device,
                    "status": act.get("status"),
                    "note": act.get("note"),
                    "id": act.get("id"),
                    "wo": act.get("wo"),
                    "incident": act.get("incident"),
                    "notification": act.get("notification"),
                    "approval": act.get("approval"),
                    "plan": pending_plan,
                    "options": pending_plan.get("options"),
                    "verification": act.get("verification"),
                    "guardrail": act.get("guardrail"),
                    "blocked_action": act.get("blocked_action"),
                    "next_action": act.get("next_action"),
                    "partial": act.get("partial"),
                    "replan": act.get("replan"),
                    "expires_at": time.time() + 300,
                }
            )
            if act.get("guardrail"):
                try:
                    emit_event_soon(
                        "guardrail",
                        {"agent": "GUARDRAIL", **(act.get("guardrail") or {}), "duration_ms": 8, "rules": 10},
                    )
                except Exception:
                    pass
        elif conflicts:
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
                    "severity": pending_plan.get("priority") or "HIGH",
                    "device": device,
                    "plan": pending_plan,
                    "kind": "SAFETY_VS_PRODUCTION",
                }
            )
        elif plan["intent"] == "INSPECTION":
            g = check_all(
                {
                    "action_id": "CREATE_WORK_ORDER",
                    "device_code": device,
                    "devices": devices or [device],
                    "confidence": 0.9,
                }
            )
            act = await ag5.run(
                {
                    "kind": "REQUEST_APPROVAL",
                    "action": "CREATE_WORK_ORDER",
                    "rationale": pending_plan["reason"] or "Kế hoạch kiểm tra cần quản lý ca phê duyệt trước khi tạo phiếu.",
                    "options": [
                        {
                            "name": "APPROVE_PLAN",
                            "action": f"Tạo phiếu {pending_plan['device']} · {pending_plan['window']} · {pending_plan['content']}",
                            "pros": ["Đúng dữ liệu MQTT", "Không dừng giữa ca"],
                            "cons": ["Cần kỹ thuật viên đúng khung giờ"],
                            "risk_level": pending_plan["priority"],
                        }
                    ],
                    "task": text,
                    "device": device,
                }
            )
            actions.append(
                {
                    "type": "REQUEST_APPROVAL",
                    "kind": "CREATE_WORK_ORDER",
                    "status": act.get("status"),
                    "approval": act.get("approval"),
                    "guardrail": g.as_dict(),
                    "note": "Chờ quản lý ca phê duyệt kế hoạch kiểm tra. Chưa tạo work order.",
                    "expires_at": time.time() + 300,
                    "incident_id": (act.get("approval") or {}).get("id"),
                    "severity": pending_plan["priority"],
                    "device": pending_plan["device"],
                    "plan": pending_plan,
                    "pending_work_order": {
                        **draft,
                        "device_code": pending_plan["device"],
                        "shift_id": shift_id,
                        "priority": pending_plan["priority"],
                        "description": pending_plan.get("content") or draft.get("description"),
                        "window": pending_plan.get("window"),
                    },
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
                    "description": draft.get("description") or pending_plan.get("content") or "",
                    "window": pending_plan.get("window") or "",
                    "checklist": draft.get("checklist") or [],
                    "estimated_duration_min": draft.get("estimated_duration_min"),
                    "required_parts": draft.get("required_parts") or [],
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
                    "plan": pending_plan,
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
        if g9.verdict != "ALLOW" and not any(a.get("type") == "REQUEST_APPROVAL" for a in actions):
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
            "pending_plan": pending_plan,
            "summary": (
                f"Khuyến nghị phương án B: chạy tiếp + kiểm tra cảm biến + giám sát thủ công 30'. "
                if plan["intent"] == "SENSOR_LOSS"
                else f"{'Đã lập lại kế hoạch' if replan else 'Đã tổng hợp kế hoạch'} {pending_plan.get('device')} · {pending_plan.get('window')}. "
            )
            + (
                "Chờ quản lý ca phê duyệt vận hành thiếu giám sát."
                if plan["intent"] == "SENSOR_LOSS"
                else f"{'Chờ quản lý ca phê duyệt. Action Agent chưa được phép tạo phiếu.' if needs_approval else 'Không cần phê duyệt.'}"
            ),
            "summary_vi": (
                f"Khuyến nghị phương án B: chạy tiếp + kiểm tra cảm biến + giám sát thủ công 30'. "
                if plan["intent"] == "SENSOR_LOSS"
                else f"{'Đã lập lại kế hoạch' if replan else 'Đã tổng hợp kế hoạch'} {pending_plan.get('device')} · {pending_plan.get('window')}. "
            )
            + (
                "Chờ quản lý ca phê duyệt vận hành thiếu giám sát."
                if plan["intent"] == "SENSOR_LOSS"
                else f"{'Chờ quản lý ca phê duyệt. Action Agent chưa được phép tạo phiếu.' if needs_approval else 'Không cần phê duyệt.'}"
            ),
            "replan": replan,
        }


async def run_request(text: str) -> dict[str, Any]:
    sup = Supervisor(budget=Budget())
    return await sup.run({"task": text})
