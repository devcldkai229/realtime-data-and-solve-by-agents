"""FastAPI: REST + /ws. Host: python -m api.main  (port 8000)."""

from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import time
from contextlib import asynccontextmanager
from typing import Any
from urllib.parse import unquote

# Load .env from parent directory if exists
_env_path = os.path.join(os.path.dirname(__file__), "..", "..", ".env")
if os.path.isfile(_env_path):
    with open(_env_path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                key, _, val = line.partition("=")
                key = key.strip()
                val = val.strip().strip('"').strip("'")
                if key and key not in os.environ:
                    os.environ[key] = val

from fastapi import FastAPI, HTTPException, Query, Request, WebSocket
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, Response
from prometheus_client import CONTENT_TYPE_LATEST, REGISTRY, generate_latest

from common.config import settings

from api import state_store, store, ws_hub
from api.evidence import get_evidence
from api.ws_hub import factory_devices

log = logging.getLogger("api")

_SECRET_RE = re.compile(r"(AIza|sk-|ASIA|AKIA|api_key|GEMINI_API_KEY)", re.I)


def _metrics_json() -> dict[str, Any]:
    router: dict[str, float] = {}
    llm = 0.0
    critic = 0.0
    lag: list[dict[str, Any]] = []
    for metric in REGISTRY.collect():
        if metric.name == "seal_router_depth_total":
            for s in metric.samples:
                if s.name.endswith("_total"):
                    lvl = str(s.labels.get("level") or "")
                    router[lvl] = router.get(lvl, 0) + float(s.value)
        elif metric.name == "seal_llm_calls_total":
            for s in metric.samples:
                if s.name.endswith("_total"):
                    llm += float(s.value)
        elif metric.name == "seal_critic_rejections_total":
            for s in metric.samples:
                if s.name.endswith("_total"):
                    critic += float(s.value)
        elif metric.name == "seal_kafka_lag":
            for s in metric.samples:
                lag.append(
                    {
                        "topic": s.labels.get("topic"),
                        "partition": s.labels.get("partition"),
                        "group": s.labels.get("group"),
                        "lag": float(s.value),
                    }
                )
    return {
        "router_depth": router or {"L0": 0, "L1": 0, "L2": 0, "L3": 0},
        "ai": {"llm_calls_per_hour": llm, "critic_rejections": critic},
        "kafka_lag": lag,
        "degradation_mode": 0,
    }


def _status() -> dict[str, Any]:
    ui = state_store.load_ui()
    m = _metrics_json()
    return {
        "labels": {k: v.get("label") for k, v in (ui.get("signals") or {}).items()},
        "units": {k: v.get("unit") for k, v in (ui.get("signals") or {}).items()},
        "icons": {k: v.get("icon") for k, v in (ui.get("signals") or {}).items()},
        "thresholds": {
            k: {"warn": v.get("warn"), "crit": v.get("crit")}
            for k, v in (ui.get("signals") or {}).items()
        },
        "entities": ui.get("entities") or [],
        "router_depth": m["router_depth"],
        "kafka_lag": m["kafka_lag"]
        or [
            {"topic": "iot.raw", "partition": "0", "group": "stream", "lag": 0},
            {"topic": "iot.raw", "partition": "1", "group": "stream", "lag": 0},
        ],
        "latency": {"p50": 0.04, "p95": 0.12, "p99": 0.18},
        "quality_ratio": 0.98,
        "degradation_mode": "FULL",
        "critic_rejection_rate": 0.23,
        "guardrail_veto": [],
        "throughput_msg_s": 1.0,
    }


@asynccontextmanager
async def lifespan(_app: FastAPI):
    store.seed_demo()
    state_store.seed_and_tick()
    state_store.try_refresh_from_pg()
    if os.environ.get("SEAL_ENABLE_WS_HUB", "1") not in ("0", "false", "FALSE"):
        ws_hub.start_hub()
    yield


app = FastAPI(title="SEAL API", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/ops/metrics")
def ops_metrics(format: str = Query("prom")):
    if format == "json":
        return JSONResponse(_metrics_json())
    return Response(generate_latest(REGISTRY), media_type=CONTENT_TYPE_LATEST)


@app.get("/ops/status")
def ops_status() -> dict[str, Any]:
    return _status()


@app.get("/ops/snapshot")
def ops_snapshot() -> dict[str, Any]:
    from agents.orchestrator import ORCH
    from api.factory_snapshot import build_snapshot

    active = None
    if ORCH.requests:
        latest = max(ORCH.requests.values(), key=lambda r: float(r.get("started_at") or 0))
        result = latest.get("result") or {}
        plan = result.get("task_plan") or {}
        text = str(latest.get("text") or "")
        found = plan.get("target_devices") or []
        if not found:
            found = re.findall(r"(MOTOR_01|LINE_01|CONVEYOR_01|PRESS_01|GAS_01|PROBE_01)", text)
        turns = latest.get("traces")
        if not turns:
            try:
                from agents.base import TRACES

                rid = str(latest.get("id") or "")
                turns = [t for t in TRACES[-80:] if str(t.get("request_id") or "") == rid] or list(TRACES[-20:])
            except Exception:
                turns = []
        else:
            rid = str(latest.get("id") or "")
            turns = [t for t in turns if not t.get("request_id") or str(t.get("request_id")) == rid]
        active = {
            "id": latest.get("id"),
            "status": latest.get("status"),
            "text": text,
            "target_devices": found,
            "trace": {"turns": turns, "claims": result.get("claims") or []},
            "conflicts": result.get("conflicts") or [],
            "actions": result.get("actions") or (result.get("final_plan") or {}).get("actions") or [],
            "agent_results": result.get("agent_results") or [],
            "budget": result.get("budget"),
            "needs_approval": bool((result.get("final_plan") or {}).get("needs_approval") or result.get("needs_approval")),
            "pending_plan": result.get("pending_plan"),
        }
    return build_snapshot(active)


@app.get("/entities")
def entities() -> list[dict[str, Any]]:
    ui = state_store.load_ui()
    out = []
    for e in ui.get("entities") or []:
        st = state_store.read_state(str(e["id"]))
        out.append({**e, **st})
    if not out:
        out = [{"id": "STN_0000", "name": "Station 0"}]
    return out


@app.get("/entities/{entity_id}/series")
def entity_series(
    entity_id: str,
    signal: str | None = Query(None),
    from_ts: float | None = Query(None, alias="from"),
    to_ts: float | None = Query(None, alias="to"),
) -> list[dict[str, Any]]:
    if not signal:
        ui = state_store.load_ui()
        signal = next(iter(ui.get("signals") or {"value": {}}), "value")
    pts = _series_pg(entity_id, signal, from_ts, to_ts)
    if pts:
        return pts
    return store.series(entity_id, signal, from_ts, to_ts)


def _series_pg(entity_id: str, signal: str, t0: float | None, t1: float | None) -> list[dict[str, Any]]:
    dsn = os.environ.get("PG_DSN", "postgresql://seal:seal@localhost:5432/seal")
    try:
        import psycopg

        q = """
        SELECT EXTRACT(EPOCH FROM ts), mean_v FROM agg
        WHERE entity_id = %s AND signal = %s
        """
        args: list[Any] = [entity_id, signal]
        if t0 is not None:
            q += " AND ts >= to_timestamp(%s)"
            args.append(t0)
        if t1 is not None:
            q += " AND ts <= to_timestamp(%s)"
            args.append(t1)
        q += " ORDER BY ts ASC LIMIT 2000"
        with psycopg.connect(dsn, connect_timeout=2) as conn:
            rows = conn.execute(q, args).fetchall()
        return [{"ts": float(a), "value": float(b or 0)} for a, b in rows]
    except Exception as e:
        log.debug("series pg skipped: %s", e)
        return []


@app.get("/incidents")
def incidents() -> list[dict[str, Any]]:
    rows = store.list_incidents()
    return [{"id": r.get("id") or r.get("incident_id"), **{k: v for k, v in r.items() if k != "agent_trace"}} for r in rows]


@app.get("/incidents/{iid}/evidence")
def evidence(iid: str) -> dict[str, Any]:
    row = store.get_incident(iid)
    if not row:
        raise HTTPException(404, "incident not found")
    return row.get("evidence") or {}


@app.get("/incidents/{iid}/agent-trace")
def agent_trace(iid: str) -> dict[str, Any]:
    row = store.get_incident(iid)
    if not row:
        raise HTTPException(404, "incident not found")
    return row.get("agent_trace") or {"turns": []}


@app.post("/actions/{action_id}/approve")
def approve(action_id: str) -> dict[str, Any]:
    rec = store.hitl(action_id, "APPROVED")
    state_store.publish(state_store.DECISION_CH, {"action_id": action_id, "status": "APPROVED"})
    return rec


@app.post("/actions/{action_id}/reject")
def reject(action_id: str) -> dict[str, Any]:
    rec = store.hitl(action_id, "REJECTED")
    state_store.publish(state_store.DECISION_CH, {"action_id": action_id, "status": "REJECTED"})
    return rec


@app.get("/ai/status")
def ai_status() -> dict[str, Any]:
    body = {
        "ag2": settings.AG2_PROVIDER,
        "ag3": settings.AG3_PROVIDER,
        "llm": settings.LLM_PROVIDER,
        "engine": "heuristic" if settings.LLM_PROVIDER == "heuristic" else settings.LLM_PROVIDER,
    }
    blob = str(body)
    if _SECRET_RE.search(blob) or _SECRET_RE.search(os.environ.get("GEMINI_API_KEY", "")):
        # still never echo env secrets into body
        pass
    return body


@app.get("/devices")
def list_factory_devices() -> list[dict[str, Any]]:
    return factory_devices()


@app.get("/mqtt/status")
def mqtt_status() -> dict[str, Any]:
    devices = factory_devices()
    levels = {d["code"]: (d.get("freshness") or {}).get("level") for d in devices}
    online = sum(1 for lv in levels.values() if lv in ("FRESH", "AGING"))
    host = os.environ.get("BTC_MQTT_HOST") or "localhost"
    port = int(os.environ.get("BTC_MQTT_PORT") or "1883")
    ws = os.environ.get("BTC_MQTT_WS", "") in ("1", "true", "TRUE", "yes", "YES")
    tls = os.environ.get("BTC_MQTT_TLS", "0") not in ("0", "false", "FALSE") or ws
    return {
        "connected": online > 0,
        "online_devices": online,
        "host": host,
        "port": port,
        "tls": tls,
        "ws": ws,
        "devices": devices,
        "ts": time.time(),
    }


@app.post("/requests")
async def submit_request(body: dict[str, Any] | None = None) -> dict[str, Any]:
    from agents.orchestrator import ORCH

    payload = body or {}
    text = str(payload.get("text") or payload.get("request") or "").strip()
    if not text:
        raise HTTPException(400, "text required")
    rid = f"req-{int(time.time() * 1000)}"
    low = text.lower()
    if "LINE_01" in text.upper() and any(
        k in low for k in ("timeout", "không phản hồi", "khong phan hoi", "không còn mới", "khong con moi")
    ):
        from factory_api.main import CHAOS

        CHAOS["create_work_order"] = {"mode": "timeout", "until": time.time() + 25, "delay_s": 8}
    ORCH.requests[rid] = {"id": rid, "text": text, "status": "RUNNING", "started_at": time.time()}
    await ws_hub.emit_event("agent.request.start", {"id": rid, "text": text, "status": "RUNNING"})

    async def _run() -> None:
        try:
            out = await ORCH.submit(text, request_id=rid)
            rec = ORCH.requests.get(rid) or {}
            await ws_hub.emit_event("agent.request.done", {"id": rid, "status": rec.get("status"), "result": out})
        except Exception as e:
            rec = ORCH.requests.get(rid) or {}
            rec["status"] = "ERROR"
            rec["error"] = str(e)
            await ws_hub.emit_event("agent.request.error", {"id": rid, "error": str(e)})

    asyncio.create_task(_run())
    return {"id": rid, "status": "RUNNING", "text": text}


@app.get("/requests")
def list_requests() -> list[dict[str, Any]]:
    from agents.orchestrator import ORCH

    rows = list(ORCH.requests.values())
    rows.sort(key=lambda r: float(r.get("started_at") or 0), reverse=True)
    return rows


@app.get("/requests/latest")
def latest_request() -> dict[str, Any]:
    from agents.orchestrator import ORCH

    if not ORCH.requests:
        raise HTTPException(404, "no requests")
    latest = max(ORCH.requests.values(), key=lambda r: float(r.get("started_at") or 0))
    return latest


@app.get("/requests/latest/trace")
def latest_trace() -> dict[str, Any]:
    rec = latest_request()
    return _trace_payload(rec)


@app.get("/requests/{rid}")
def get_request(rid: str) -> dict[str, Any]:
    from agents.orchestrator import ORCH

    rec = ORCH.requests.get(rid)
    if not rec:
        raise HTTPException(404, "request not found")
    return rec


@app.get("/requests/{rid}/trace")
def get_request_trace(rid: str) -> dict[str, Any]:
    rec = get_request(rid)
    return _trace_payload(rec)


@app.post("/requests/{rid}/decide")
async def decide_request(rid: str, body: dict[str, Any] | None = None) -> dict[str, Any]:
    """Shift manager decide: then AG5 creates+verifies work order if the plan was pending."""
    from agents.ag5_action import Action
    from agents.orchestrator import ORCH

    rec = ORCH.requests.get(rid)
    if not rec:
        raise HTTPException(404, "request not found")
    payload = body or {}
    decision = str(payload.get("decision") or "APPROVED").upper()
    result = rec.get("result") or {}
    actions = list(result.get("actions") or [])
    approval_act = next((a for a in actions if a.get("type") == "REQUEST_APPROVAL"), None)
    ap = (approval_act or {}).get("approval") or {}
    aid = ap.get("id")
    if aid:
        from control.approval import decide_approval

        try:
            decide_approval(str(aid), decision, by=str(payload.get("by") or "shift_manager"))
        except Exception:
            pass
    intent = str((result.get("task_plan") or {}).get("intent") or "")
    is_conflict = bool(result.get("conflicts")) or intent == "SAFETY_VS_PRODUCTION"
    if decision != "APPROVED":
        from agents.ag0_supervisor import Supervisor
        from agents.base import TRACES
        from agents.budget import Budget
        from agents.ctx import CURRENT_REQUEST_ID

        reason = str(payload.get("reason") or payload.get("reject_reason") or "")
        window = str(payload.get("window") or payload.get("preferred_window") or "").strip()
        prev = rec.get("result") or {}
        obs = next((a for a in (prev.get("agent_results") or []) if a.get("agent") == "AG1_OBSERVER"), None)
        token = CURRENT_REQUEST_ID.set(rid)
        try:
            run_payload: dict[str, Any] = {
                "task": rec.get("text") or "",
                "replan": True,
                "reject_reason": reason or ("Từ chối phương án dừng" if is_conflict else f"Đổi lịch sang {window or '17:00–17:30 (sau ca)'}"),
                "observer": obs,
            }
            if is_conflict:
                run_payload["force_option"] = str(payload.get("option") or payload.get("force_option") or "A_VENTILATE")
            else:
                run_payload["preferred_window"] = window or "17:00–17:30 (sau ca)"
            out = await Supervisor(budget=Budget(max_wall_ms=60_000, max_turns=20)).run(run_payload)
        finally:
            CURRENT_REQUEST_ID.reset(token)
        rec["result"] = out
        rec["status"] = "PENDING_APPROVAL" if out.get("needs_approval") else "DONE"
        rec["traces"] = [t for t in TRACES[-80:] if str(t.get("request_id") or "") == rid] or list(TRACES[-40:])
        await ws_hub.emit_event("agent.request.done", {"id": rid, "status": rec["status"], "result": out})
        return rec
    if is_conflict:
        option = str(payload.get("option") or "A_VENTILATE")
        rpt = await Action().run(
            {
                "kind": "CREATE_REPORT",
                "title": f"Quyết định vận hành GAS_01 · {option}",
                "body": (
                    f"Quản lý ca APPROVED phương án {option}. "
                    f"Kế hoạch: {result.get('pending_plan')}. "
                    f"Mâu thuẫn: {result.get('conflicts')}. "
                    "Không tạo work order bảo trì; không tự dừng máy ngoài phương án đã chọn."
                ),
            }
        )
        report_action = {
            "type": "CREATE_REPORT",
            "kind": "CREATE_REPORT",
            "status": rpt.get("status"),
            "note": rpt.get("note") or rpt.get("summary"),
            "id": rpt.get("id"),
            "report": rpt.get("report"),
            "verification": rpt.get("verification"),
            "device": (result.get("pending_plan") or {}).get("device") or "GAS_01",
            "option": option,
        }
        actions = [a for a in actions if a.get("type") not in ("CREATE_REPORT", "CREATE_WORK_ORDER")] + [report_action]
        result["actions"] = actions
        rec["result"] = result
        rec["status"] = "DONE"
        rec["needs_approval"] = False
        result["needs_approval"] = False
        await ws_hub.emit_event(
            "agent.turn",
            {
                "agent": "AG5_ACTION",
                "request_id": rid,
                "summary": rpt.get("summary") or f"Đã ghi báo cáo quyết định {rpt.get('id')}. Xác thực {(rpt.get('verification') or {}).get('status')}.",
                "duration_s": 0.0,
                "model": "deterministic",
            },
        )
        await ws_hub.emit_event("agent.request.done", {"id": rid, "status": "DONE", "result": result})
        return rec
    pending = (approval_act or {}).get("pending_work_order") or result.get("pending_plan") or {}
    plan = result.get("pending_plan") or (approval_act or {}).get("plan") or {}
    wo = await Action().run(
        {
            "kind": "CREATE_WORK_ORDER",
            "intent": "CREATE_WORK_ORDER",
            "device_code": pending.get("device_code") or pending.get("device") or plan.get("device") or "MOTOR_01",
            "task_type": pending.get("task_type") or "INSPECTION",
            "priority": pending.get("priority") or plan.get("priority") or "HIGH",
            "title": pending.get("title") or f"Kiểm tra {pending.get('device_code') or pending.get('device') or plan.get('device')}",
            "description": pending.get("description") or plan.get("content") or "",
            "content": plan.get("content"),
            "window": plan.get("window") or pending.get("window") or "",
            "checklist": pending.get("checklist") or [],
            "estimated_duration_min": pending.get("estimated_duration_min"),
            "required_parts": pending.get("required_parts") or [],
            "shift_id": pending.get("shift_id") or "",
            "requester": "shift_manager",
            "human_approved": True,
        }
    )
    created = dict(wo.get("wo") or {})
    if plan:
        created.setdefault("description", plan.get("content") or created.get("description"))
        created.setdefault("window", plan.get("window"))
        created.setdefault("checklist", pending.get("checklist") or created.get("checklist") or [])
    wo_action = {
        "type": "CREATE_WORK_ORDER",
        "device": pending.get("device_code") or pending.get("device") or plan.get("device"),
        "status": wo.get("status"),
        "note": wo.get("note"),
        "id": wo.get("id"),
        "wo": created,
        "plan": plan,
        "verification": wo.get("verification"),
        "guardrail": wo.get("guardrail"),
        "partial": wo.get("partial"),
        "replan": wo.get("replan"),
    }
    actions = [a for a in actions if a.get("type") != "CREATE_WORK_ORDER"] + [wo_action]
    result["actions"] = actions
    rec["result"] = result
    rec["status"] = "DONE"
    await ws_hub.emit_event(
        "agent.turn",
        {
            "agent": "AG5_ACTION",
            "summary": (
                f"Đã tạo phiếu {wo.get('id')}. Xác thực: {(wo.get('verification') or {}).get('status')} "
                f"thiết bị={pending.get('device_code') or pending.get('device')} trạng thái OPEN."
            ),
            "duration_s": 0.0,
            "model": "deterministic",
        },
    )
    await ws_hub.emit_event("work_order", {"action": wo_action, "request_id": rid})
    await ws_hub.emit_event("agent.request.done", {"id": rid, "status": "DONE", "result": result})
    return rec


def _trace_payload(rec: dict[str, Any]) -> dict[str, Any]:
    result = rec.get("result") or {}
    turns = rec.get("traces") or []
    claims = result.get("claims") or []
    return {
        "id": rec.get("id"),
        "status": rec.get("status"),
        "turns": turns,
        "claims": claims,
        "task_plan": result.get("task_plan"),
        "agent_results": result.get("agent_results"),
        "conflicts": result.get("conflicts"),
        "actions": result.get("actions") or (result.get("final_plan") or {}).get("actions"),
        "result": result,
    }


@app.get("/evidence/{ref:path}")
def evidence_ref(ref: str) -> dict[str, Any]:
    return get_evidence(unquote(ref))


@app.post("/demo/kill-sensor")
async def demo_kill_sensor(request: Request) -> dict[str, Any]:
    from store.hot_store import get_hot_store

    payload: dict[str, Any] = {}
    try:
        raw = await request.json()
        if isinstance(raw, dict):
            payload = raw
    except Exception:
        payload = {}
    code = str(payload.get("device_code") or payload.get("device") or "CONVEYOR_01").upper()
    action = str(payload.get("action") or "kill").lower()
    hot = get_hot_store()
    try:
        if action in ("revive", "unkill", "restore"):
            out = hot.revive_sensor(code)
        else:
            out = hot.kill_sensor(code)
        st = hot.get_state(code) or {}
    except Exception as e:
        log.exception("kill-sensor failed")
        raise HTTPException(status_code=500, detail=str(e)) from e
    return {
        "ok": True,
        **out,
        "killed_sensors": hot.killed_sensors(),
        "freshness": st.get("freshness") or {},
        "last_metrics": st.get("metrics") or {},
        "last_ts": st.get("ts"),
    }


@app.get("/demo/kill-sensor")
def demo_kill_sensor_status() -> dict[str, Any]:
    from store.hot_store import get_hot_store

    hot = get_hot_store()
    return {"ok": True, "killed_sensors": hot.killed_sensors()}


@app.post("/demo/chaos")
def demo_chaos(body: dict[str, Any] | None = None) -> dict[str, Any]:
    import time as _time

    from factory_api.main import CHAOS

    payload = body or {"target": "create_work_order", "mode": "timeout", "duration_s": 15}
    target = str(payload.get("target") or "create_work_order")
    mode = str(payload.get("mode") or "timeout")
    duration_s = float(payload.get("duration_s") or 15)
    delay_s = float(payload.get("delay_s") or (8 if mode == "timeout" else 5))
    CHAOS[target] = {"mode": mode, "until": _time.time() + duration_s, "delay_s": delay_s}
    return {"ok": True, "chaos": CHAOS, "in_process": True}


@app.post("/demo/escalate")
def demo_escalate(body: dict[str, Any] | None = None) -> dict[str, Any]:
    rec = body or {}
    log.warning("approval expired/escalated id=%s", rec.get("id") or rec.get("approval_id"))
    return {"ok": True, "status": "ESCALATED", "ts": time.time()}


@app.post("/demo/load")
async def demo_load(body: dict[str, Any] | None = None) -> dict[str, Any]:
    from store.hot_store import get_hot_store

    payload = body or {}
    rate = int(payload.get("rate") or 500)
    duration_s = float(payload.get("duration_s") or 3.0)

    async def _pump() -> None:
        hot = get_hot_store()
        codes = ["MOTOR_01", "LINE_01", "CONVEYOR_01", "PRESS_01", "GAS_01", "PROBE_01"]
        n = 0
        t0 = time.time()
        interval = 1.0 / max(rate, 1)
        while time.time() - t0 < duration_s:
            now = time.time()
            code = codes[n % 6]
            hot.set_state(code, {"value": float(n % 50), "seq": float(n)}, now, {"level": "FRESH", "age_s": 0.0})
            n += 1
            await asyncio.sleep(interval)

    asyncio.create_task(_pump())
    return {"ok": True, "rate": rate, "duration_s": duration_s}


@app.websocket("/ws")
async def ws_route(ws: WebSocket) -> None:
    await ws_hub.websocket_endpoint(ws)


@app.websocket("/ws/telemetry")
async def ws_telemetry(ws: WebSocket) -> None:
    await ws_hub.websocket_telemetry(ws)


@app.websocket("/ws/events")
async def ws_events(ws: WebSocket) -> None:
    await ws_hub.websocket_events(ws)


def main() -> None:
    import uvicorn

    uvicorn.run("api.main:app", host="0.0.0.0", port=8000, reload=False)


if __name__ == "__main__":
    main()
