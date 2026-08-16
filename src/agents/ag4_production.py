"""AG-4 Production: shift, urgent orders, downtime cost."""

from __future__ import annotations

from typing import Any

from agents.base import AgentContext, BaseAgent
from agents.tools import call
from common.format_vi import fmt_vnd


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
        pref = str(payload.get("preferred_window") or "").strip()
        intent = str(payload.get("intent") or "")
        window = pref if (intent == "INSPECTION" and pref) else ("14:00–14:30 (giao ca)" if intent == "INSPECTION" else None)
        if intent == "SENSOR_LOSS":
            rec_action = "KEEP_RUNNING_MANUAL_COUNT"
            rationale = (
                "Sản lượng không đo được (thiếu CONVEYOR_01.speed/load). "
                "Đề xuất đếm thủ công hoặc ước lượng từ dòng điện động cơ kèm sai số ±12%. "
                f"Dừng {downtime:.0f} phút ≈ {fmt_vnd(est_cost)} — không khuyến nghị dừng nếu motor còn kéo tải."
            )
        rationale = (
            f"Quản lý ca yêu cầu đổi lịch. Đề xuất khung {window}, không dừng băng chuyền lúc thanh tra / giữa ca."
            if intent == "INSPECTION" and pref
            else (
                "Ca tới tải cao / đơn gấp. Đề xuất kiểm tra 30 phút giao ca để tránh đền hợp đồng."
                if rec_action == "INSPECT_AT_HANDOVER"
                else (
                    f"Giữ nhịp vì {len(urgent)} đơn gấp; dừng {downtime:.0f} phút ước tính {fmt_vnd(est_cost)}. "
                    "Ưu tiên thông gió, không dừng line trừ khi quản lý ca chọn PA B."
                    if urgent
                    else "Có thể tạm dừng kiểm tra"
                )
            )
        )
        ai_note = ""
        try:
            llm_out = self.llm(
                f"Ảnh hưởng sản xuất: {len(urgent)} đơn gấp, downtime {int(downtime)} phút, cost={fmt_vnd(est_cost)}. "
                "Không bịa số. Trả lời ngắn tiếng Việt."
            )
            ai_note = str(llm_out.get("text") or "")[:800]
        except Exception:
            ai_note = ""
        claims = [
            {
                "statement": f"{len(urgent)} đơn gấp",
                "evidence": {"type": "production_orders", "ref": orders.get("ref") or "orders:0"},
            },
            {
                "statement": f"Chi phí dừng {int(downtime)} phút = {fmt_vnd(est_cost)}",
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
                "rationale": rationale,
                "window": window if rec_action == "INSPECT_AT_HANDOVER" else None,
            },
            "proposed_window": window if rec_action == "INSPECT_AT_HANDOVER" else None,
            "summary": (
                f"Sản lượng không đo được (thiếu CONVEYOR_01). Đếm thủ công hoặc ước lượng từ dòng motor ±12%. "
                f"{len(urgent)} đơn gấp; dừng {downtime:.0f} phút ≈ {fmt_vnd(est_cost)}."
                if intent == "SENSOR_LOSS"
                else (
                f"Đã hủy khung giờ cũ và đề xuất lại: {window} (tránh gián đoạn CONVEYOR_01 / lúc thanh tra)."
                if intent == "INSPECTION" and pref
                else (
                    f"Đã đối chiếu lịch sản xuất. Đề xuất thực hiện vào khung giờ giao ca ({window}) để tránh làm gián đoạn dây chuyền CONVEYOR_01."
                    if rec_action == "INSPECT_AT_HANDOVER"
                    else (
                        f"{len(urgent)} đơn gấp ({', '.join(str(x) for x in affected[:4]) or '—'}); "
                        f"dừng {downtime:.0f} phút ≈ {fmt_vnd(est_cost)}. Khuyến nghị KEEP_RUNNING / thông gió, không tự dừng line."
                    )
                )
                )
            ),
            "summary_vi": (
                f"Sản lượng không đo được (thiếu CONVEYOR_01). Đếm thủ công hoặc ước lượng từ dòng motor ±12%. "
                f"{len(urgent)} đơn gấp; dừng {downtime:.0f} phút ≈ {fmt_vnd(est_cost)}."
                if intent == "SENSOR_LOSS"
                else (
                f"Đã hủy khung giờ cũ và đề xuất lại: {window} (tránh gián đoạn CONVEYOR_01 / lúc thanh tra)."
                if intent == "INSPECTION" and pref
                else (
                    f"Đã đối chiếu lịch sản xuất. Đề xuất thực hiện vào khung giờ giao ca ({window}) để tránh làm gián đoạn dây chuyền CONVEYOR_01."
                    if rec_action == "INSPECT_AT_HANDOVER"
                    else (
                        f"{len(urgent)} đơn gấp ({', '.join(str(x) for x in affected[:4]) or '—'}); "
                        f"dừng {downtime:.0f} phút ≈ {fmt_vnd(est_cost)}. Khuyến nghị KEEP_RUNNING / thông gió, không tự dừng line."
                    )
                )
                )
            ),
            "ai_note": ai_note,
            "claims": claims,
        }
