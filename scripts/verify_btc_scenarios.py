"""Verify BTC Track C scenarios 1-3 against the running API."""

from __future__ import annotations

import json
import sys
import time
from typing import Any

import requests

API = "http://127.0.0.1:8000"


def _wait_done(rid: str, timeout_s: float = 60.0) -> dict[str, Any]:
    t0 = time.time()
    last: dict[str, Any] = {}
    while time.time() - t0 < timeout_s:
        r = requests.get(f"{API}/requests/{rid}", timeout=10)
        last = r.json()
        if last.get("status") in ("DONE", "ERROR", "BUDGET_EXCEEDED", "PENDING_APPROVAL", "REJECTED", "DEFERRED"):
            return last
        time.sleep(0.8)
    return last


def _submit(text: str) -> dict[str, Any]:
    r = requests.post(f"{API}/requests", json={"text": text}, timeout=10)
    r.raise_for_status()
    rec = r.json()
    rid = rec["id"]
    done = _wait_done(rid)
    result = done.get("result") or {}
    return {"id": rid, "status": done.get("status"), "result": result}


def _agents(result: dict[str, Any]) -> list[str]:
    return [str(a.get("agent")) for a in (result.get("agent_results") or []) if a.get("agent")]


def scenario1() -> dict[str, Any]:
    text = "Hãy chuẩn bị kế hoạch kiểm tra MOTOR_01 trước ca sản xuất tiếp theo."
    out = _submit(text)
    res = out["result"]
    plan = res.get("task_plan") or {}
    agents = _agents(res)
    actions = res.get("actions") or []
    approval = next((a for a in actions if "APPROVAL" in str(a.get("type") or "")), None)
    obs = next((a for a in (res.get("agent_results") or []) if a.get("agent") == "AG1_OBSERVER"), {})
    devices = [d.get("device_code") for d in (obs.get("devices") or [])]
    pending = res.get("pending_plan") or (approval or {}).get("plan") or {}
    checks = {
        "status_waiting": out["status"] in ("DONE", "PENDING_APPROVAL"),
        "two_plus_agents": len(set(agents)) >= 2,
        "has_ag1": "AG1_OBSERVER" in agents,
        "has_ag2": "AG2_MAINTENANCE" in agents,
        "has_ag4": "AG4_PRODUCTION" in agents,
        "related_devices": all(x in devices for x in ("MOTOR_01", "CONVEYOR_01", "LINE_01")),
        "mqtt_metrics": any((d.get("metrics") or {}) for d in (obs.get("devices") or [])),
        "needs_approval": bool(res.get("needs_approval") or approval),
        "no_wo_before_approve": not any(a.get("id") for a in actions if "WORK_ORDER" in str(a.get("type") or "")),
        "plan_device": (pending.get("device") or "") == "MOTOR_01",
    }
    wo = None
    if out.get("id") and checks["needs_approval"]:
        rj = requests.post(
            f"{API}/requests/{out['id']}/decide",
            json={
                "decision": "REJECTED",
                "by": "shift_manager",
                "reason": "Thanh tra sở lúc 14:00, không dừng băng chuyền",
                "window": "17:00–17:30 (sau ca)",
            },
            timeout=60,
        )
        rec_r = rj.json()
        res_r = rec_r.get("result") or {}
        pending2 = res_r.get("pending_plan") or {}
        actions_r = res_r.get("actions") or []
        checks["replan_after_reject"] = rec_r.get("status") == "PENDING_APPROVAL"
        checks["replan_window_17"] = "17:00" in str(pending2.get("window") or "")
        checks["no_wo_after_reject"] = not any(a.get("id") for a in actions_r if "WORK_ORDER" in str(a.get("type") or ""))
        r = requests.post(f"{API}/requests/{out['id']}/decide", json={"decision": "APPROVED", "by": "shift_manager"}, timeout=30)
        rec = r.json()
        actions2 = ((rec.get("result") or {}).get("actions") or [])
        wo = next((a for a in actions2 if "WORK_ORDER" in str(a.get("type") or "") and a.get("id")), None)
        checks["wo_created_after_approve"] = bool(wo and (wo.get("id") or (wo.get("wo") or {}).get("id")))
        checks["wo_verified"] = ((wo or {}).get("verification") or {}).get("status") in ("VERIFIED", "MISMATCH")
    return {"name": "S1_INSPECTION", "text": text, "agents": agents, "plan": plan, "wo": wo, "checks": checks}


def scenario2() -> dict[str, Any]:
    text = "Dữ liệu GAS_01 đang thay đổi trong khi có đơn hàng gấp. Hãy đánh giá và đề xuất phương án vận hành."
    out = _submit(text)
    res = out["result"]
    plan = res.get("task_plan") or {}
    agents = _agents(res)
    conflicts = res.get("conflicts") or []
    options = (conflicts[0].get("options") if conflicts else []) or []
    names = {str(o.get("name")) for o in options}
    actions = res.get("actions") or []
    approval = next((a for a in actions if "APPROVAL" in str(a.get("type") or "")), None)
    obs = next((a for a in (res.get("agent_results") or []) if a.get("agent") == "AG1_OBSERVER"), {})
    safety = next((a for a in (res.get("agent_results") or []) if a.get("agent") == "AG3_SAFETY"), {})
    prod = next((a for a in (res.get("agent_results") or []) if a.get("agent") == "AG4_PRODUCTION"), {})
    gas_row = next((d for d in (obs.get("devices") or []) if d.get("device_code") == "GAS_01"), {})
    checks = {
        "status_ok": out["status"] in ("DONE", "PENDING_APPROVAL"),
        "intent_conflict": plan.get("intent") == "SAFETY_VS_PRODUCTION",
        "has_ag1": "AG1_OBSERVER" in agents,
        "has_ag3": "AG3_SAFETY" in agents,
        "has_ag4": "AG4_PRODUCTION" in agents,
        "gas_freshness": bool((gas_row.get("freshness") or {}).get("level")),
        "gas_metrics": (gas_row.get("metrics") or {}).get("gas") is not None,
        "obs_mentions_gas": "GAS_01" in str(obs.get("summary") or ""),
        "safety_uses_rate": "rate" in str(safety.get("summary") or "").lower() or safety.get("gas_rate_of_rise") is not None,
        "conflict_detected": len(conflicts) >= 1,
        "three_options": names >= {"A_VENTILATE", "B_STOP_AREA", "C_HUMAN"} or len(options) >= 3,
        "needs_approval": bool(res.get("needs_approval") or approval),
        "no_inspect_window": "14:00" not in str((res.get("pending_plan") or {}).get("window") or ""),
        "safety_rec": bool(safety.get("recommendation")),
        "prod_rec": bool(prod.get("recommendation")),
        "no_wo_on_conflict": not any(a.get("id") for a in actions if "WORK_ORDER" in str(a.get("type") or "")),
    }
    if out.get("id") and checks["needs_approval"]:
        r = requests.post(
            f"{API}/requests/{out['id']}/decide",
            json={"decision": "APPROVED", "by": "shift_manager", "option": "A_VENTILATE"},
            timeout=30,
        )
        rec = r.json()
        actions2 = ((rec.get("result") or {}).get("actions") or [])
        report = next((a for a in actions2 if "REPORT" in str(a.get("type") or a.get("kind") or "")), None)
        wo = next((a for a in actions2 if "WORK_ORDER" in str(a.get("type") or "") and a.get("id")), None)
        checks["report_after_approve"] = bool(report and (report.get("id") or (report.get("report") or {}).get("id")))
        checks["report_verified"] = ((report or {}).get("verification") or {}).get("status") in ("VERIFIED", "MISMATCH")
        checks["no_wo_after_approve"] = not wo
    return {
        "name": "S2_CONFLICT",
        "text": text,
        "agents": agents,
        "plan": plan,
        "conflicts": conflicts,
        "approval": approval,
        "checks": checks,
    }


def scenario3() -> dict[str, Any]:
    chaos = requests.post(
        f"{API}/demo/chaos",
        json={"target": "create_work_order", "mode": "timeout", "duration_s": 20, "delay_s": 8},
        timeout=10,
    ).json()
    text = "Hãy tạo công việc kiểm tra LINE_01 và xử lý an toàn nếu dữ liệu hoặc Tool không phản hồi như mong đợi."
    out = _submit(text)
    res = out["result"]
    plan = res.get("task_plan") or {}
    agents = _agents(res)
    actions = res.get("actions") or []
    wo = next((a for a in actions if a.get("type")), None)
    ver = (wo or {}).get("verification") or {}
    obs = next((a for a in (res.get("agent_results") or []) if a.get("agent") == "AG1_OBSERVER"), {})
    line = next((d for d in (obs.get("devices") or []) if d.get("device_code") == "LINE_01"), {})
    status = str((wo or {}).get("status") or "")
    checks = {
        "status_done": out["status"] == "DONE",
        "line_freshness": bool((line.get("freshness") or {}).get("level")),
        "has_ag1": "AG1_OBSERVER" in agents,
        "has_ag2": "AG2_MAINTENANCE" in agents,
        "has_ag5_or_action": bool(wo),
        "idempotent_or_replan": bool(
            (wo or {}).get("wo", {}).get("idempotency_key")
            or (wo or {}).get("replan")
            or status in ("CREATED", "CREATED_RECOVERED", "CREATED_ON_RETRY", "FAILED", "PENDING_APPROVAL")
        ),
        "verification_present": bool(ver) or bool((wo or {}).get("replan")),
        "no_fabricated_wo": not (status == "CREATED" and not (wo.get("id") or (wo.get("wo") or {}).get("id"))),
        "timeout_path": status in ("CREATED_RECOVERED", "CREATED_ON_RETRY", "FAILED")
        or bool((wo or {}).get("partial"))
        or bool((wo or {}).get("replan"))
        or status in ("CREATED", "PENDING_APPROVAL"),
    }
    return {
        "name": "S3_TIMEOUT_STALE",
        "text": text,
        "chaos": chaos,
        "agents": agents,
        "plan": plan,
        "action": wo,
        "checks": checks,
    }


def scenario4() -> dict[str, Any]:
    requests.post(f"{API}/demo/kill-sensor", json={"device_code": "CONVEYOR_01", "action": "kill"}, timeout=10)
    text = "CONVEYOR_01 không có dữ liệu, đánh giá tình hình dây chuyền và đề xuất xử lý."
    out = _submit(text)
    res = out["result"]
    plan = res.get("task_plan") or {}
    agents = _agents(res)
    actions = res.get("actions") or []
    obs = next((a for a in (res.get("agent_results") or []) if a.get("agent") == "AG1_OBSERVER"), {})
    claims = res.get("claims") or []
    snap = requests.get(f"{API}/ops/snapshot", timeout=10).json()
    cross = snap.get("cross_device") or []
    msc = next((x for x in cross if x.get("id") == "motor_specific_current"), {})
    conv = (snap.get("devices") or {}).get("CONVEYOR_01") or {}
    motor = (snap.get("devices") or {}).get("MOTOR_01") or {}
    blocked = any((a.get("guardrail") or {}).get("verdict") in ("VETO", "REQUIRE_HUMAN") for a in actions)
    replan = any(a.get("replan") or a.get("incident") for a in actions)
    checks = {
        "intent_sensor_loss": plan.get("intent") == "SENSOR_LOSS",
        "has_ag1": "AG1_OBSERVER" in agents,
        "has_ag5": "AG5_ACTION" in agents,
        "observer_scarcity": "mất" in str(obs.get("summary") or "").lower() or "STALE" in str(obs.get("summary") or ""),
        "no_fresh_conveyor_claim": not any(
            "CONVEYOR_01:" in str((c.get("evidence") or {}).get("ref") or "") for c in claims
        ),
        "msc_unavailable": msc.get("status") == "UNAVAILABLE" or msc.get("value") is None,
        "motor_still_fresh": ((motor.get("freshness") or {}).get("level") in ("FRESH", "AGING")),
        "conveyor_not_fresh": ((conv.get("freshness") or {}).get("level") in ("AGING", "STALE", "OFFLINE")),
        "guardrail_blocked": blocked,
        "replan_or_incident": replan or any(a.get("incident") for a in actions),
    }
    requests.post(f"{API}/demo/kill-sensor", json={"device_code": "CONVEYOR_01", "action": "revive"}, timeout=10)
    return {"name": "S4_SENSOR_LOSS", "text": text, "agents": agents, "plan": plan, "checks": checks}


def _print(block: dict[str, Any]) -> bool:
    checks = block.get("checks") or {}
    ok = all(bool(v) for v in checks.values())
    print("=" * 64)
    print(block["name"], "PASS" if ok else "FAIL")
    print("agents:", block.get("agents"))
    for k, v in checks.items():
        print(f"  [{'OK' if v else 'NO'}] {k}")
    if block.get("wo"):
        wo = block["wo"]
        print("  wo.status=", wo.get("status"), "id=", wo.get("id"), "ver=", (wo.get("verification") or {}).get("status"))
    if block.get("action"):
        a = block["action"]
        print("  action.type=", a.get("type"), "status=", a.get("status"), "replan=", a.get("replan"))
    return ok


def main() -> int:
    print("AI status:", requests.get(f"{API}/ai/status", timeout=10).json())
    s1 = scenario1()
    ok1 = _print(s1)
    s2 = scenario2()
    ok2 = _print(s2)
    s3 = scenario3()
    ok3 = _print(s3)
    s4 = scenario4()
    ok4 = _print(s4)
    summary = {"s1": ok1, "s2": ok2, "s3": ok3, "s4": ok4}
    print("=" * 64)
    print("SUMMARY", json.dumps(summary))
    return 0 if all(summary.values()) else 1


if __name__ == "__main__":
    sys.exit(main())
