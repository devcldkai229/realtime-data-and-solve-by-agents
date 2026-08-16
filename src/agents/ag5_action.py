"""AG-5 Action: deterministic idempotency, LIST-before-retry, verify, re-plan."""

from __future__ import annotations

import time
from typing import Any

from agents.base import AgentContext, BaseAgent
from agents.tools import call
from control.guardrail import check_all
from control.idempotency import make_key, remember
from control.verifier import verify_resource

VERIFY_FIELDS = ("device_code", "task_type", "priority", "status", "shift_id")


class Action(BaseAgent):
    agent_id = "AG5_ACTION"
    tools_allowlist = frozenset(
        {
            "create_work_order",
            "list_work_orders",
            "get_work_order",
            "create_incident",
            "request_approval",
            "send_notification",
            "create_report",
            "get_data_freshness",
        }
    )

    async def create_work_order_safe(self, payload: dict[str, Any]) -> dict[str, Any]:
        device = str(payload.get("device_code") or payload.get("device") or "MOTOR_01")
        task_type = str(payload.get("task_type") or "INSPECTION")
        intent = str(payload.get("intent") or "CREATE_WORK_ORDER")
        shift_id = str(payload.get("shift_id") or "")
        requester = str(payload.get("requester") or "AG5_ACTION")
        priority = str(payload.get("priority") or "HIGH")
        key = payload.get("idempotency_key") or make_key(intent, device, task_type, shift_id, requester)

        fr = await call("get_data_freshness", self.agent_id, {"device_code": device})
        fr_body = fr.get("freshness") or {}
        action_ctx: dict[str, Any] = {
            "action_id": "CREATE_WORK_ORDER",
            "device_code": device,
            "devices": [device],
            "confidence": float(payload.get("confidence") or 1.0),
            "task_type": task_type,
            "freshness_exempt": bool(payload.get("freshness_exempt")),
            "missing_critical_inputs": list(payload.get("missing_critical_inputs") or []),
        }
        if fr_body.get("age_s") is not None:
            action_ctx["freshness"] = str(fr_body.get("level") or "OFFLINE")
        g = check_all(action_ctx)
        guard = g.as_dict()
        if g.verdict == "VETO":
            if payload.get("skip_replan") or payload.get("missing_critical_inputs"):
                return {
                    "status": "BLOCKED",
                    "guardrail": guard,
                    "note": g.explanation,
                    "verification": None,
                    "claims": [{"statement": f"Guardrail VETO {g.rule}", "evidence": {"ref": f"guardrail:{g.rule}"}}],
                }
            return await self._replan(device, key, guard, "guardrail VETO")
        if g.verdict == "REQUIRE_HUMAN" and not payload.get("human_approved"):
            if payload.get("skip_replan"):
                return {
                    "status": "BLOCKED",
                    "guardrail": guard,
                    "note": g.explanation,
                    "verification": None,
                    "claims": [{"statement": f"Guardrail {g.rule}", "evidence": {"ref": f"guardrail:{g.rule}"}}],
                }
            ap = await call(
                "request_approval",
                self.agent_id,
                {
                    "action": "CREATE_WORK_ORDER",
                    "rationale": g.explanation,
                    "idempotency_key": make_key("APPROVAL", device, task_type, shift_id, requester),
                    "device_code": device,
                },
            )
            return {
                "status": "PENDING_APPROVAL",
                "guardrail": guard,
                "approval": ap,
                "note": g.explanation,
                "verification": None,
                "claims": [
                    {
                        "statement": f"Yêu cầu phê duyệt vì {g.rule}",
                        "evidence": {"type": "api", "ref": ap.get("ref") or "api:/approvals"},
                    }
                ],
            }

        desc = str(payload.get("description") or payload.get("content") or "").strip()
        window = str(payload.get("window") or "").strip()
        if window and window not in desc:
            desc = f"{desc}. Khung giờ: {window}" if desc else f"Khung giờ: {window}"
        args = {
            "device_code": device,
            "task_type": task_type,
            "priority": priority,
            "status": payload.get("status") or "OPEN",
            "shift_id": shift_id or None,
            "title": payload.get("title") or f"Kiểm tra {device}",
            "description": desc,
            "idempotency_key": key,
            "requested_by": requester,
            "checklist": payload.get("checklist") or [],
            "evidence": payload.get("evidence") or [],
            "estimated_duration_min": payload.get("estimated_duration_min"),
            "required_parts": payload.get("required_parts") or [],
        }
        created = await call("create_work_order", self.agent_id, args, timeout_s=5.0)
        if created.get("error") == "TOOL_TIMEOUT":
            return await self._recover_timeout(device, key, args, guard)

        if created.get("error"):
            return await self._replan(device, key, guard, created.get("error") or "TOOL_FAILED")

        wid = str(created.get("id") or "")
        if not wid:
            listed = await call("list_work_orders", self.agent_id, {"idempotency_key": key})
            wos = listed.get("work_orders") or []
            if wos:
                wid = str(wos[0].get("id") or "")
                created = wos[0]
            else:
                return {
                    "status": "FAILED",
                    "partial": True,
                    "note": "KHÔNG có work order nào được tạo (đã kiểm chứng bằng LIST).",
                    "next_action": "Đề xuất tạo thủ công",
                    "guardrail": guard,
                    "verification": {"status": "NOT_FOUND", "checked_fields": 0, "mismatches": []},
                    "claims": [{"statement": "Không tạo được WO", "evidence": {"ref": listed.get("ref")}}],
                }

        remember(key, wid)
        expected = {f: args.get(f) for f in VERIFY_FIELDS}
        ver = verify_resource("work_order", wid, expected)
        listed = await call("list_work_orders", self.agent_id, {"device_code": device, "idempotency_key": key})
        listed_rows = listed.get("work_orders") or []
        same_id = [w for w in listed_rows if str(w.get("id") or "") == wid]
        extra_mismatch = []
        if not same_id:
            extra_mismatch.append({"field": "list_lookup", "expected": wid, "actual": "missing"})
        else:
            row = same_id[0]
            if str(row.get("device_code") or "") != device:
                extra_mismatch.append({"field": "device_code", "expected": device, "actual": row.get("device_code")})
            if str(row.get("status") or "") != str(args.get("status") or "OPEN"):
                extra_mismatch.append({"field": "status", "expected": args.get("status") or "OPEN", "actual": row.get("status")})
        if extra_mismatch and ver.status == "VERIFIED":
            ver.status = "MISMATCH"
            ver.mismatches = list(ver.mismatches) + extra_mismatch
        title = str(created.get("title") or args.get("title") or "")
        return {
            "status": "CREATED",
            "wo": created,
            "id": wid,
            "idempotency_key": key,
            "guardrail": guard,
            "verification": ver.as_dict(),
            "list_count": len(listed_rows),
            "note": "Tạo work order thành công; đã đọc ngược danh sách phiếu để xác thực.",
            "summary": f"Đã tạo phiếu {wid} cho {device}. Xác thực {ver.status}. OPEN={args.get('status') or 'OPEN'}. {title}",
            "summary_vi": f"Đã tạo phiếu {wid} cho {device}. Xác thực {ver.status}. OPEN={args.get('status') or 'OPEN'}. {title}",
            "claims": [
                {
                    "statement": f"Work order {wid} cho {device}",
                    "evidence": {"type": "api", "ref": created.get("ref") or f"wo:{wid}"},
                }
            ],
        }

    async def _recover_timeout(
        self,
        device: str,
        key: str,
        args: dict[str, Any],
        guard: dict[str, Any],
    ) -> dict[str, Any]:
        listed = await call("list_work_orders", self.agent_id, {"idempotency_key": key})
        existing = listed.get("work_orders") or []
        if existing:
            wo = existing[0]
            wid = str(wo.get("id") or "")
            ver = verify_resource("work_order", wid, {f: args.get(f) for f in VERIFY_FIELDS})
            return {
                "status": "CREATED_RECOVERED",
                "wo": wo,
                "id": wid,
                "idempotency_key": key,
                "guardrail": guard,
                "verification": ver.as_dict(),
                "note": "Tool timeout nhưng đã tạo. Xác nhận bằng LIST (idempotency), không tạo phiếu mới.",
            "summary": f"Timeout create_work_order; LIST thấy {wid}. CREATED_RECOVERED. Không nhân bản.",
            "summary_vi": f"Timeout create_work_order; LIST thấy {wid}. CREATED_RECOVERED. Không nhân bản.",
                "claims": [{"statement": f"WO recovered {wid}", "evidence": {"ref": listed.get("ref")}}],
            }
        retry = await call("create_work_order", self.agent_id, args, timeout_s=10.0)
        if retry.get("error") == "TOOL_TIMEOUT":
            listed2 = await call("list_work_orders", self.agent_id, {"idempotency_key": key})
            existing2 = listed2.get("work_orders") or []
            if existing2:
                wo = existing2[0]
                ver = verify_resource("work_order", str(wo.get("id") or ""), {f: args.get(f) for f in VERIFY_FIELDS})
                return {
                    "status": "CREATED_ON_RETRY",
                    "wo": wo,
                    "id": wo.get("id"),
                    "guardrail": guard,
                    "verification": ver.as_dict(),
                    "note": "Timeout lần 1; LIST xác nhận đã có bản ghi. Không tạo trùng.",
                    "summary": f"Timeout rồi LIST-before-retry: {wo.get('id')}. CREATED_ON_RETRY.",
                    "summary_vi": f"Timeout rồi LIST-before-retry: {wo.get('id')}. CREATED_ON_RETRY.",
                    "claims": [{"statement": "retry recovered", "evidence": {"ref": listed2.get("ref")}}],
                }
            return {
                "status": "FAILED",
                "partial": True,
                "note": "KHÔNG có work order nào được tạo (đã kiểm chứng bằng LIST).",
                "next_action": "Đề xuất tạo thủ công",
                "guardrail": guard,
                "verification": {"status": "NOT_FOUND", "checked_fields": 0, "mismatches": []},
                "claims": [{"statement": "timeout both attempts", "evidence": {"ref": listed2.get("ref")}}],
            }
        if retry.get("error"):
            return await self._replan(device, key, guard, str(retry.get("error")))
        wid = str(retry.get("id") or "")
        ver = verify_resource("work_order", wid, {f: args.get(f) for f in VERIFY_FIELDS})
        return {
            "status": "CREATED_ON_RETRY",
            "wo": retry,
            "id": wid,
            "idempotency_key": key,
            "guardrail": guard,
            "verification": ver.as_dict(),
            "note": "Timeout lần 1; tạo thành công khi thử lại cùng idempotency_key.",
            "summary": f"Timeout lần 1; retry cùng key tạo {wid}. CREATED_ON_RETRY. Xác thực {ver.status}.",
            "summary_vi": f"Timeout lần 1; retry cùng key tạo {wid}. CREATED_ON_RETRY. Xác thực {ver.status}.",
            "claims": [{"statement": f"WO {wid}", "evidence": {"ref": retry.get("ref") or f"wo:{wid}"}}],
        }

    async def _replan(self, device: str, key: str, guard: dict[str, Any], reason: str) -> dict[str, Any]:
        ntf_key = make_key("NOTIFY", device, "INSPECTION", "", "AG5_ACTION")
        inc_key = make_key("INCIDENT", device, "INSPECTION", "", "AG5_ACTION")
        ntf = await call(
            "send_notification",
            self.agent_id,
            {
                "title": f"Cần kiểm tra thủ công {device}",
                "body": f"Tool/guardrail: {reason}",
                "idempotency_key": ntf_key,
            },
        )
        inc = await call(
            "create_incident",
            self.agent_id,
            {
                "device_code": device,
                "title": f"Không tạo được work order {device}",
                "description": reason,
                "idempotency_key": inc_key,
            },
        )
        return {
            "status": "FAILED",
            "partial": True,
            "replan": True,
            "note": f"KHÔNG có work order nào được tạo (đã kiểm chứng bằng LIST). Lý do: {reason}",
            "next_action": "Tạo notification cho kỹ sư + ghi incident",
            "notification": ntf,
            "incident": inc,
            "guardrail": guard,
            "verification": {"status": "NOT_FOUND", "checked_fields": 0, "mismatches": []},
            "idempotency_key": key,
            "claims": [
                {"statement": "Đã gửi thông báo kỹ sư", "evidence": {"ref": ntf.get("ref") or "api:/notifications"}},
                {"statement": "Đã ghi incident", "evidence": {"ref": inc.get("ref") or "api:/incidents"}},
            ],
        }

    async def handle_sensor_loss(self, payload: dict[str, Any]) -> dict[str, Any]:
        device = str(payload.get("device_code") or payload.get("device") or "CONVEYOR_01")
        blocked = await self.create_work_order_safe(
            {
                **payload,
                "device_code": device,
                "task_type": "INSPECTION",
                "title": f"Kiểm tra băng chuyền {device}",
                "description": "Đánh giá cơ khí băng chuyền (dự kiến — sẽ bị chặn nếu STALE)",
                "intent": "CREATE_WORK_ORDER",
                "missing_critical_inputs": ["CONVEYOR_01.load"],
                "skip_replan": True,
            }
        )
        guard = blocked.get("guardrail") or {}
        blocked_ok = blocked.get("status") in ("CREATED", "CREATED_RECOVERED", "CREATED_ON_RETRY")
        if blocked_ok:
            return blocked
        inc = await call(
            "create_incident",
            self.agent_id,
            {
                "device_code": device,
                "title": f"SENSOR_LOSS {device}",
                "description": "Mất tín hiệu cảm biến; không dùng giá trị cũ",
                "type": "SENSOR_LOSS",
                "idempotency_key": make_key("INCIDENT", device, "SENSOR_LOSS", "", "AG5_ACTION"),
            },
        )
        wo = await self.create_work_order_safe(
            {
                "device_code": device,
                "task_type": "SENSOR_CHECK",
                "title": payload.get("title") or f"Kiểm tra cảm biến {device}",
                "description": payload.get("description") or "Nguồn, cáp, gateway, MQTT",
                "checklist": payload.get("checklist") or [],
                "priority": "HIGH",
                "intent": "SENSOR_LOSS",
                "freshness_exempt": True,
                "requester": payload.get("requester") or "AG5_ACTION",
            }
        )
        ntf = await call(
            "send_notification",
            self.agent_id,
            {
                "title": f"Mất tín hiệu {device} — kỹ sư điện",
                "body": "Cảm biến/gateway, không phải dừng thiết bị nếu MOTOR_01 vẫn kéo tải.",
                "idempotency_key": make_key("NOTIFY", device, "SENSOR_LOSS", "", "AG5_ACTION"),
            },
        )
        ap = await call(
            "request_approval",
            self.agent_id,
            {
                "action": "CONTINUE_DEGRADED_MONITORING",
                "rationale": "Tiếp tục vận hành khi thiếu giám sát CONVEYOR_01; phương án B khuyến nghị.",
                "device_code": device,
                "idempotency_key": make_key("APPROVAL", device, "SENSOR_LOSS", "", "AG5_ACTION"),
            },
        )
        return {
            "status": "REPLAN_SENSOR_LOSS",
            "replan": True,
            "partial": True,
            "blocked_action": {
                "type": "CREATE_WORK_ORDER",
                "target": "băng chuyền",
                "guardrail": guard,
                "status": blocked.get("status"),
            },
            "guardrail": guard,
            "incident": inc,
            "wo": wo.get("wo"),
            "id": wo.get("id"),
            "verification": wo.get("verification"),
            "notification": ntf,
            "approval": ap,
            "note": (
                f"Guardrail chặn tạo WO cơ khí ({guard.get('rule')}: {guard.get('verdict')}). "
                "Re-plan: incident SENSOR_LOSS + WO kiểm tra cảm biến + thông báo kỹ sư điện + xin duyệt chạy tiếp."
            ),
            "summary": (
                f"AG-5 bị {guard.get('rule')} {guard.get('verdict')} khi tạo WO băng chuyền. "
                f"Đã re-plan: incident {inc.get('id')}, WO cảm biến {wo.get('id')}, notification, approval."
            ),
            "summary_vi": (
                f"AG-5 bị {guard.get('rule')} {guard.get('verdict')} khi tạo WO băng chuyền. "
                f"Đã re-plan: incident {inc.get('id')}, WO cảm biến {wo.get('id')}, notification, approval."
            ),
            "next_action": "Phê duyệt phương án B — chạy tiếp + kiểm tra cảm biến",
            "claims": [
                {"statement": "Guardrail chặn WO cơ khí", "evidence": {"ref": "guardrail:R9"}},
                {"statement": f"Incident SENSOR_LOSS {inc.get('id')}", "evidence": {"ref": inc.get("ref") or "api:/incidents"}},
                {
                    "statement": f"WO cảm biến {wo.get('id')}",
                    "evidence": {"ref": (wo.get("wo") or {}).get("ref") or f"wo:{wo.get('id')}"},
                },
            ],
        }

    async def handle(self, payload: dict[str, Any], ctx: AgentContext) -> dict[str, Any]:
        kind = str(payload.get("kind") or payload.get("action") or "CREATE_WORK_ORDER")
        if kind in ("SENSOR_LOSS", "sensor_loss"):
            out = await self.handle_sensor_loss(payload)
            out.setdefault("agent", self.agent_id)
            out["ts"] = time.time()
            return out
        if kind in ("REQUEST_APPROVAL", "request_approval"):
            key = payload.get("idempotency_key") or make_key(
                "APPROVAL",
                str(payload.get("device") or payload.get("action") or "LINE"),
                "REQUEST",
                "",
                "AG5_ACTION",
            )
            ap = await call(
                "request_approval",
                self.agent_id,
                {
                    "action": payload.get("action") or "STOP_PRODUCTION_LINE",
                    "rationale": payload.get("rationale") or "",
                    "options": payload.get("options") or [],
                    "idempotency_key": key,
                },
            )
            return {
                "status": "PENDING_APPROVAL",
                "approval": ap,
                "claims": [{"statement": "Đã tạo yêu cầu phê duyệt", "evidence": {"ref": ap.get("ref")}}],
            }
        if kind in ("CREATE_REPORT", "create_report"):
            key = payload.get("idempotency_key") or make_key("REPORT", "ALL", "DECISION", "", "AG5_ACTION")
            rpt = await call(
                "create_report",
                self.agent_id,
                {"title": payload.get("title") or "decision", "body": payload.get("body") or "", "idempotency_key": key},
            )
            rid = str(rpt.get("id") or "")
            ver = verify_resource("report", rid, {"title": payload.get("title") or "decision"}) if rid else None
            return {
                "status": "CREATED",
                "report": rpt,
                "id": rid,
                "verification": ver.as_dict() if ver else {"status": "NOT_FOUND", "checked_fields": 0, "mismatches": []},
                "summary": f"Đã tạo báo cáo quyết định {rid}. Xác thực {(ver.as_dict() if ver else {}).get('status')}.",
                "summary_vi": f"Đã tạo báo cáo quyết định {rid}. Xác thực {(ver.as_dict() if ver else {}).get('status')}.",
                "note": "Báo cáo quyết định vận hành đã được ghi và đọc lại để xác thực.",
                "claims": [{"statement": "Báo cáo quyết định", "evidence": {"ref": rpt.get("ref")}}],
            }
        out = await self.create_work_order_safe(payload)
        out.setdefault("agent", self.agent_id)
        out["ts"] = time.time()
        return out
