"""Track C agent tools — allowlist, ref on every read, write via Factory API."""

from __future__ import annotations

import asyncio
import inspect
import logging
import time
from dataclasses import dataclass, field
from typing import Any, Callable

from common.devices import DeviceRegistry
from common.metrics import tool_authorization_denied
from store.hot_store import get_hot_store

log = logging.getLogger("agents.tools")
TRACES: list[dict[str, Any]] = []

AG0 = "AG0_SUPERVISOR"
AG1 = "AG1_OBSERVER"
AG2 = "AG2_MAINTENANCE"
AG3 = "AG3_SAFETY"
AG4 = "AG4_PRODUCTION"
AG5 = "AG5_ACTION"

READ_IOT = {AG0, AG1, AG3, AG4}
READ_OBS = {AG1, AG3, AG4}
MAINT = {AG2, AG0}
PROD = {AG4, AG0}
SAFE = {AG3, AG0}
ACT = {AG5}


@dataclass
class Tool:
    name: str
    allowed_agents: frozenset[str]
    timeout_s: float
    schema: dict[str, Any]
    is_read_only: bool
    handler: Callable[..., Any]
    sample: dict[str, Any] = field(default_factory=dict)

    async def execute(self, args: dict[str, Any] | None = None) -> dict[str, Any]:
        payload = args or {}
        if inspect.iscoroutinefunction(self.handler):
            result = await self.handler(**payload)
        else:
            result = await asyncio.to_thread(self.handler, **payload)
        if inspect.isawaitable(result):
            result = await result
        if isinstance(result, dict) and "ref" not in result and self.is_read_only:
            result["ref"] = f"tool:{self.name}"
        return result


TOOLS: dict[str, Tool] = {}


def tool(
    *,
    name: str,
    allowed_agents: set[str],
    timeout_s: float = 2.0,
    schema: dict[str, Any] | None = None,
    is_read_only: bool = True,
    sample: dict[str, Any] | None = None,
):
    def deco(fn: Callable[..., Any]) -> Callable[..., Any]:
        TOOLS[name] = Tool(
            name=name,
            allowed_agents=frozenset(allowed_agents),
            timeout_s=timeout_s,
            schema=schema or {},
            is_read_only=is_read_only,
            handler=fn,
            sample=sample or {},
        )
        return fn

    return deco


def sample_args(name: str) -> dict[str, Any]:
    t = TOOLS[name]
    return dict(t.sample)


def _client():
    from fastapi.testclient import TestClient
    from factory_api.main import app

    return TestClient(app)


def _hot():
    return get_hot_store()


def _devices() -> DeviceRegistry:
    return DeviceRegistry.from_path("domain_pack/devices.yaml")


def _trace(agent: str, name: str, args: dict[str, Any], result: dict[str, Any]) -> None:
    TRACES.append({"agent": agent, "tool": name, "args": args, "result_keys": list(result), "ts": time.time()})
    if len(TRACES) > 2000:
        del TRACES[:500]
    try:
        from agents.ctx import CURRENT_REQUEST_ID
        from api.ws_hub import emit_event_soon

        err = result.get("error")
        emit_event_soon(
            "agent.tool",
            {
                "agent": agent,
                "tool": name,
                "error": err,
                "ref": result.get("ref"),
                "id": result.get("id"),
                "request_id": CURRENT_REQUEST_ID.get(),
            },
        )
    except Exception:
        pass


async def call(
    name: str,
    agent: str,
    args: dict[str, Any] | None = None,
    timeout_s: float | None = None,
) -> dict[str, Any]:
    t = TOOLS.get(name)
    if t is None:
        return {"error": "UNKNOWN_TOOL", "tool": name}
    if agent not in t.allowed_agents:
        tool_authorization_denied.labels(tool=name, agent=agent).inc()
        out = {"error": "TOOL_NOT_ALLOWED", "tool": name, "agent": agent}
        _trace(agent, name, args or {}, out)
        return out
    payload = args or {}
    try:
        result = await asyncio.wait_for(t.execute(payload), timeout=timeout_s if timeout_s is not None else t.timeout_s)
    except asyncio.TimeoutError:
        result = {"error": "TOOL_TIMEOUT", "tool": name}
    except Exception as e:
        log.debug("tool %s failed: %s", name, e)
        result = {"error": "TOOL_FAILED", "tool": name, "detail": str(e)}
    if not isinstance(result, dict):
        result = {"value": result, "ref": f"tool:{name}"}
    _trace(agent, name, payload, result)
    return result


@tool(
    name="get_device_state",
    allowed_agents=READ_OBS | {AG0},
    timeout_s=2.0,
    sample={"device_code": "MOTOR_01"},
)
def get_device_state(device_code: str) -> dict[str, Any]:
    st = _hot().get_state(device_code)
    ts = float(st.get("ts") or time.time())
    fr = st.get("freshness") or {}
    if not fr:
        fr = {"age_s": None, "level": "OFFLINE"}
    return {
        "device_code": device_code,
        "metrics": st.get("metrics") or {},
        "freshness": {
            "age_s": fr.get("age_s"),
            "level": fr.get("level") or "OFFLINE",
            "flags": fr.get("flags") or [],
            "quality_ratio": fr.get("quality_ratio"),
        },
        "quality_flags": fr.get("flags") or st.get("quality_flags") or [],
        "quality_ratio": fr.get("quality_ratio"),
        "ts": ts,
        "ref": f"{device_code}:state:{int(ts)}",
    }


@tool(
    name="get_device_history",
    allowed_agents=READ_OBS | {AG0, AG2},
    sample={"device_code": "MOTOR_01", "metric": "vibration"},
)
def get_device_history(device_code: str, metric: str = "vibration", window_s: float = 600.0) -> dict[str, Any]:
    now = time.time()
    pts = _hot().get_series(device_code, metric, now - window_s, now)
    return {
        "device_code": device_code,
        "metric": metric,
        "points": [{"ts": t, "value": v} for t, v in pts],
        "ref": f"{device_code}:{metric}:history:{int(now)}",
    }


@tool(
    name="get_derived_metrics",
    allowed_agents=READ_OBS | {AG0, AG2},
    sample={"device_code": "MOTOR_01"},
)
def get_derived_metrics(device_code: str) -> dict[str, Any]:
    d = _hot().get_derived(device_code)
    return {"device_code": device_code, "derived": d, "ref": f"derived:{device_code}:{int(time.time())}"}


@tool(
    name="get_data_freshness",
    allowed_agents=READ_IOT | {AG2, AG5},
    sample={"device_code": "MOTOR_01"},
)
def get_data_freshness(device_code: str) -> dict[str, Any]:
    st = _hot().get_state(device_code)
    fr = st.get("freshness") or {"age_s": None, "level": "OFFLINE"}
    return {
        "device_code": device_code,
        "freshness": fr,
        "ref": f"{device_code}:freshness:{int(st.get('ts') or 0)}",
    }


@tool(name="list_devices", allowed_agents={AG0, AG1, AG5}, sample={})
def list_devices() -> dict[str, Any]:
    reg = _devices()
    items = []
    for code, spec in reg.devices.items():
        st = _hot().get_state(code)
        fr = st.get("freshness") or {"level": "OFFLINE"}
        items.append(
            {
                "code": code,
                "type": spec.type,
                "criticality": spec.criticality,
                "related_devices": spec.related_devices,
                "freshness": fr,
            }
        )
    return {"devices": items, "ref": f"devices:list:{int(time.time())}"}


@tool(
    name="get_maintenance_history",
    allowed_agents=MAINT,
    timeout_s=3.0,
    sample={"device_code": "MOTOR_01"},
)
def get_maintenance_history(device_code: str) -> dict[str, Any]:
    r = _client().get(f"/devices/{device_code}/maintenance-history")
    data = r.json() if r.status_code == 200 else []
    return {"device_code": device_code, "history": data, "ref": f"maint:{device_code}"}


@tool(name="search_manual", allowed_agents=MAINT, sample={"q": "vong bi MOTOR"})
def search_manual(q: str) -> dict[str, Any]:
    r = _client().get("/manuals/search", params={"q": q})
    data = r.json() if r.status_code == 200 else []
    return {"query": q, "hits": data[:5], "ref": f"manual:{q[:40]}"}


@tool(name="get_spare_parts", allowed_agents=MAINT, sample={"device_code": "MOTOR_01"})
def get_spare_parts(device_code: str = "") -> dict[str, Any]:
    params = {"device": device_code} if device_code else {}
    r = _client().get("/inventory/parts", params=params)
    data = r.json() if r.status_code == 200 else []
    return {"parts": data, "ref": f"parts:{device_code or 'all'}"}


@tool(
    name="estimate_duration",
    allowed_agents=MAINT,
    sample={"task_type": "INSPECTION", "device_code": "MOTOR_01"},
)
def estimate_duration(task_type: str = "INSPECTION", device_code: str = "MOTOR_01") -> dict[str, Any]:
    table = {"INSPECTION": 45, "REPAIR": 120, "REPLACEMENT": 180, "CALIBRATION": 60}
    mins = table.get(str(task_type).upper(), 60)
    return {
        "device_code": device_code,
        "task_type": task_type,
        "estimated_duration_min": mins,
        "ref": f"duration:{device_code}:{task_type}:{mins}",
    }


@tool(name="get_shift_schedule", allowed_agents=PROD | {AG1}, sample={})
def get_shift_schedule() -> dict[str, Any]:
    r = _client().get("/shift-schedule")
    data = r.json() if r.status_code == 200 else []
    return {"shifts": data, "ref": f"shift:{int(time.time())}"}


@tool(name="get_production_orders", allowed_agents=PROD | {AG1, AG3}, sample={})
def get_production_orders() -> dict[str, Any]:
    r = _client().get("/production-orders")
    data = r.json() if r.status_code == 200 else []
    return {"orders": data, "ref": f"orders:{int(time.time())}"}


@tool(
    name="estimate_downtime_cost",
    allowed_agents=PROD,
    sample={"downtime_min": 15},
)
def estimate_downtime_cost(downtime_min: float = 15.0) -> dict[str, Any]:
    r = _client().get("/production-orders")
    orders = r.json() if r.status_code == 200 else []
    urgent = [o for o in orders if int(o.get("urgent") or 0)]
    penalty = sum(float(o.get("penalty_vnd") or 0) for o in urgent) if urgent else 0.0
    cost = penalty * min(1.0, float(downtime_min) / 60.0)
    return {
        "downtime_min": downtime_min,
        "estimated_cost_vnd": cost,
        "affected_orders": [o.get("code") or o.get("id") for o in urgent],
        "ref": f"cost:{int(downtime_min)}:{int(cost)}",
    }


@tool(name="get_safety_rules", allowed_agents=SAFE, sample={"device_code": "GAS_01"})
def get_safety_rules(device_code: str = "GAS_01") -> dict[str, Any]:
    rules = [
        {
            "id": "GAS_RATE",
            "text": "Dùng gas_rate_of_rise (ppm/min), không chỉ ppm tuyệt đối. >5 warn, >10 critical.",
            "device": "GAS_01",
        },
        {
            "id": "ISO_VIB",
            "text": "ISO 10816 nhóm 2: zone C (≥2.8 mm/s RMS) cần kế hoạch sửa; zone D dừng.",
            "device": "MOTOR_01",
        },
        {
            "id": "FRESHNESS",
            "text": "STALE/OFFLINE: không dùng làm căn cứ quyết định tự động.",
            "device": "*",
        },
    ]
    hit = [x for x in rules if x["device"] in (device_code, "*")]
    return {"device_code": device_code, "rules": hit, "ref": f"safety:{device_code}"}


def _write(path: str, body: dict[str, Any], idempotency_key: str) -> dict[str, Any]:
    r = _client().post(path, json=body, headers={"Idempotency-Key": idempotency_key})
    data = r.json() if r.content else {}
    if not isinstance(data, dict):
        data = {"body": data}
    data["http_status"] = r.status_code
    data["ref"] = f"api:{path}:{data.get('id') or idempotency_key}"
    if r.status_code >= 400:
        data["error"] = data.get("error") or f"HTTP_{r.status_code}"
    return data


@tool(
    name="create_work_order",
    allowed_agents=ACT,
    timeout_s=5.0,
    is_read_only=False,
    sample={"device_code": "MOTOR_01", "task_type": "INSPECTION", "idempotency_key": "idem_sample"},
)
def create_work_order(
    device_code: str,
    task_type: str = "INSPECTION",
    idempotency_key: str = "",
    **extra: Any,
) -> dict[str, Any]:
    if not idempotency_key:
        return {"error": "IDEMPOTENCY_KEY_REQUIRED"}
    body = {"device_code": device_code, "task_type": task_type, **extra}
    return _write("/work-orders", body, idempotency_key)


@tool(
    name="list_work_orders",
    allowed_agents=ACT | {AG0, AG2},
    is_read_only=True,
    sample={"device_code": "MOTOR_01"},
)
def list_work_orders(device_code: str = "", idempotency_key: str = "") -> dict[str, Any]:
    params: dict[str, str] = {}
    if device_code:
        params["device_code"] = device_code
    if idempotency_key:
        params["idempotency_key"] = idempotency_key
    r = _client().get("/work-orders", params=params)
    data = r.json() if r.status_code == 200 else []
    return {"work_orders": data, "ref": f"wo:list:{device_code or idempotency_key or 'all'}"}


@tool(
    name="get_work_order",
    allowed_agents=ACT | {AG0},
    sample={"work_order_id": "WO-0000"},
)
def get_work_order(work_order_id: str) -> dict[str, Any]:
    r = _client().get(f"/work-orders/{work_order_id}")
    data = r.json() if r.status_code == 200 else {"error": "NOT_FOUND"}
    if isinstance(data, dict):
        data["ref"] = f"wo:{work_order_id}"
        return data
    return {"work_order": data, "ref": f"wo:{work_order_id}"}


@tool(
    name="create_incident",
    allowed_agents=ACT,
    timeout_s=5.0,
    is_read_only=False,
    sample={"device_code": "GAS_01", "idempotency_key": "idem_inc"},
)
def create_incident(device_code: str, idempotency_key: str = "", **extra: Any) -> dict[str, Any]:
    if not idempotency_key:
        return {"error": "IDEMPOTENCY_KEY_REQUIRED"}
    return _write("/incidents", {"device_code": device_code, **extra}, idempotency_key)


@tool(
    name="request_approval",
    allowed_agents=ACT | {AG0},
    timeout_s=5.0,
    is_read_only=False,
    sample={"action": "STOP_PRODUCTION_LINE", "idempotency_key": "idem_ap"},
)
def request_approval(action: str, idempotency_key: str = "", **extra: Any) -> dict[str, Any]:
    if not idempotency_key:
        return {"error": "IDEMPOTENCY_KEY_REQUIRED"}
    return _write("/approvals", {"action": action, **extra}, idempotency_key)


@tool(
    name="send_notification",
    allowed_agents=ACT,
    timeout_s=5.0,
    is_read_only=False,
    sample={"title": "alert", "idempotency_key": "idem_ntf"},
)
def send_notification(title: str, idempotency_key: str = "", **extra: Any) -> dict[str, Any]:
    if not idempotency_key:
        return {"error": "IDEMPOTENCY_KEY_REQUIRED"}
    return _write("/notifications", {"title": title, **extra}, idempotency_key)


@tool(
    name="create_report",
    allowed_agents=ACT | {AG0},
    timeout_s=5.0,
    is_read_only=False,
    sample={"title": "decision", "idempotency_key": "idem_rpt"},
)
def create_report(title: str, idempotency_key: str = "", **extra: Any) -> dict[str, Any]:
    if not idempotency_key:
        return {"error": "IDEMPOTENCY_KEY_REQUIRED"}
    return _write("/reports", {"title": title, **extra}, idempotency_key)
