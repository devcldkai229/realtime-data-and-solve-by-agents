"""AG-2 Maintenance: checklist with expected values from ISO / manuals."""

from __future__ import annotations

from typing import Any

from agents.base import AgentContext, BaseAgent
from agents.tools import call

ISO_VIB_EXPECTED = {
    "step": "Đo rung RMS ISO 10816 nhóm 2",
    "text": "Đo vibration RMS 1 phút tại gối đỡ",
    "expected": "≤ 2.8 mm/s (zone B); cảnh báo zone C ≥2.8; dừng zone D ≥4.5",
    "source": "ISO 10816-3 group 2",
}


class Maintenance(BaseAgent):
    agent_id = "AG2_MAINTENANCE"
    tools_allowlist = frozenset(
        {
            "get_maintenance_history",
            "search_manual",
            "get_spare_parts",
            "estimate_duration",
        }
    )

    async def handle(self, payload: dict[str, Any], ctx: AgentContext) -> dict[str, Any]:
        devices = list(payload.get("devices") or payload.get("target_devices") or ["MOTOR_01"])
        code = devices[0]
        intent = str(payload.get("intent") or "")
        observer = payload.get("observer") or {}
        obs_row = next((d for d in (observer.get("devices") or []) if d.get("device_code") == code), {}) or {}
        metrics = obs_row.get("metrics") or {}
        flags = obs_row.get("quality_flags") or []
        temp_pct = obs_row.get("temp_trend_pct_5m")
        priority = str(observer.get("recommended_priority") or "MEDIUM")
        hist = await call("get_maintenance_history", self.agent_id, {"device_code": code})
        manual = await call("search_manual", self.agent_id, {"q": f"kiem tra {code} vong bi"})
        parts = await call("get_spare_parts", self.agent_id, {"device_code": code})
        dur = await call("estimate_duration", self.agent_id, {"task_type": "INSPECTION", "device_code": code})

        hits = manual.get("hits") or []
        hit_text = ""
        if hits and isinstance(hits[0], dict):
            hit_text = str(hits[0].get("body") or hits[0].get("title") or "")[:200]
        part_list = parts.get("parts") or []
        required = []
        for p in part_list[:3]:
            if isinstance(p, dict):
                required.append(p.get("name") or p.get("sku") or p.get("id"))
        duration = dur.get("estimated_duration_min") or 30
        vib = metrics.get("vibration")
        temp = metrics.get("temperature")
        hot = (temp is not None and float(temp) >= 70) or (temp_pct is not None and float(temp_pct) >= 3)
        shaky = (vib is not None and float(vib) >= 2.5) or "IMPOSSIBLE_RATE" in flags
        if shaky or hot:
            priority = "HIGH"
        electrical = code.startswith("LINE_")
        sensor_loss = intent == "SENSOR_LOSS" or str((obs_row.get("freshness") or {}).get("level") or "") in ("STALE", "OFFLINE")
        content: list[str] = []
        if sensor_loss:
            content.append("Chuyển trọng tâm từ thiết bị sang cảm biến: kiểm tra nguồn, cáp, gateway, địa chỉ MQTT")
            content.append("Không thể đánh giá tình trạng cơ khí băng chuyền khi thiếu dữ liệu tốc độ và tải")
        elif electrical:
            content.append("Kiểm tra điện áp/dòng LINE, đối chiếu timestamp/freshness")
            content.append("Nếu dữ liệu STALE hoặc Tool timeout: LIST work order trước khi retry, không tạo trùng")
        else:
            if shaky:
                content.append("Bảo dưỡng vòng bi trục động cơ, kiểm tra độ đồng tâm khớp nối")
            if hot:
                content.append("Tra mỡ chịu nhiệt, kiểm tra nhiệt stator")
            if not content:
                content.append("Kiểm tra định kỳ ISO 10816 và đo dòng/nhiệt")
        if sensor_loss:
            checklist = [
                {
                    "step": "Nguồn cảm biến",
                    "text": "Kiểm tra 24VDC / cầu chì / connector cảm biến tốc độ-tải",
                    "expected": "Có nguồn; LED gateway nhấp",
                    "source": "manual sensor",
                },
                {
                    "step": "Cáp và gateway",
                    "text": "Đường tín hiệu, cổng MQTT, topic mapping",
                    "expected": "Topic đúng device_code; không kẹt STUCK_AT",
                    "source": "mapping.yaml",
                },
                {
                    "step": "Hạn chế chẩn đoán cơ khí",
                    "text": "Không đánh giá vòng bi/băng chuyền khi thiếu speed/load",
                    "expected": "Ghi UNAVAILABLE, không dùng giá trị cũ",
                    "source": "AG1 Observer",
                },
            ]
            draft = {
                "device_code": code,
                "task_type": "SENSOR_CHECK",
                "priority": "HIGH",
                "title": f"Kiểm tra cảm biến {code} (mất tín hiệu)",
                "description": "; ".join(content),
                "checklist": checklist,
                "estimated_duration_min": duration,
                "required_parts": required,
            }
        elif electrical:
            checklist = [
                {
                    "step": "Đối chiếu freshness LINE_01",
                    "text": "Đọc voltage/current và age_s từ HotStore; không dùng số bịa",
                    "expected": "FRESH hoặc AGING; nếu STALE/OFFLINE ghi rõ không làm căn cứ chính",
                    "source": "IoT Observer get_data_freshness",
                },
                {
                    "step": "An toàn điện / LOTO",
                    "text": "; ".join(content),
                    "expected": "Khóa nguồn trước khi mở tủ; đo cách điện sau khi cô lập",
                    "source": "manual LINE_01",
                },
                {
                    "step": "Xử lý Tool không phản hồi",
                    "text": "Nếu create_work_order timeout: list_work_orders theo idempotency_key rồi mới retry",
                    "expected": "CREATED_RECOVERED / CREATED_ON_RETRY / FAILED+partial — không nhân bản phiếu",
                    "source": "AG5 idempotency",
                },
            ]
        else:
            checklist = [
                dict(ISO_VIB_EXPECTED),
                {
                    "step": "Bảo dưỡng vòng bi / tra mỡ",
                    "text": "; ".join(content),
                    "expected": "Rung ≤ 2.8 mm/s; nhiệt không tăng tiếp sau tra mỡ",
                    "source": "IoT Observer + ISO 10816",
                },
                {
                    "step": "Đối chiếu lịch sử bảo trì",
                    "text": "Xem lần sửa gần nhất và phụ tùng còn tồn",
                    "expected": hit_text or "Có biên bản bảo trì trong 6 tháng",
                    "source": "manual/maintenance_history",
                },
            ]
        claims = [
            {
                "statement": f"Lịch sử bảo trì {code}",
                "evidence": {"type": "maintenance_history", "ref": hist.get("ref") or f"maint:{code}"},
            },
            {
                "statement": f"Thời lượng ước tính {duration} phút",
                "evidence": {"type": "duration", "ref": dur.get("ref") or f"duration:{code}:INSPECTION"},
            },
            {
                "statement": "Nội dung kỹ thuật dựa trên dữ liệu IoT",
                "evidence": {"type": "manual", "ref": (obs_row.get("ref") or manual.get("ref") or "manual:ISO10816")},
            },
        ]
        summary = (
            f"Ưu tiên HIGH. Kiểm tra cảm biến {code} (nguồn/cáp/gateway/MQTT). "
            "Không thể đánh giá tình trạng cơ khí khi thiếu tốc độ và tải."
            if sensor_loss
            else (
                f"Ưu tiên {priority}. " + "; ".join(content)
                + (f" (rung={vib}, nhiệt={temp})" if vib is not None or temp is not None else "")
            )
        )
        plan = {
            "checklist": checklist,
            "content": content,
            "estimated_duration_min": duration,
            "required_parts": required,
            "required_skills": ["thợ điện", "đo rung"],
            "safety_precautions": ["Khóa LOTO trước khi mở nắp gối đỡ", "PPE"],
        }
        if not sensor_loss:
            draft = {
                "device_code": code,
                "task_type": "INSPECTION",
                "priority": priority,
                "title": f"{'Khẩn cấp: ' if priority == 'HIGH' else ''}Kiểm tra {code} trước ca",
                "description": "; ".join(content),
                "checklist": checklist,
                "estimated_duration_min": duration,
                "required_parts": required,
            }
        ai_note = ""
        try:
            llm_out = self.llm(
                f"Tóm tắt kế hoạch kiểm tra {code}. Nội dung={content}. Ưu tiên={priority}. "
                "Không bịa số. Trả lời ngắn tiếng Việt."
            )
            ai_note = str(llm_out.get("text") or "")[:800]
        except Exception:
            ai_note = ""
        return {
            "agent": self.agent_id,
            "inspection_plan": plan,
            "work_order_draft": draft,
            "summary": summary,
            "summary_vi": summary,
            "ai_note": ai_note,
            "claims": claims,
            "recommendation": "CREATE_WORK_ORDER",
        }
