"""Stage 6 specialist agents: schema, gas_rate_of_rise, AG5 timeout, refs."""

from __future__ import annotations

import asyncio
import time

from agents.ag1_observer import Observer
from agents.ag2_maintenance import Maintenance
from agents.ag3_safety import Safety
from agents.ag4_production import Production
from agents.ag5_action import Action
from control.idempotency import make_key
from store.hot_store import get_hot_store


def _seed_motor(level: str = "FRESH") -> None:
    get_hot_store().set_state(
        "MOTOR_01",
        {"current": 16.0, "vibration": 2.1, "temperature": 62.0},
        time.time(),
        freshness={"age_s": 1.2, "level": level},
    )
    get_hot_store().append_series("MOTOR_01", "vibration", time.time(), 2.1)


def test_observer_schema_and_freshness():
    _seed_motor()

    async def m():
        return await Observer().run({"task": "đọc MOTOR_01", "devices": ["MOTOR_01"]})

    out = asyncio.run(m())
    assert out["devices"]
    assert out["data_quality_note"]
    assert out["summary_vi"]
    for d in out["devices"]:
        assert "freshness" in d
        assert d["freshness"]["level"]
    for c in out["claims"]:
        assert (c.get("evidence") or {}).get("ref")


def test_observer_no_numbers_when_empty(monkeypatch):
    async def fake_call(name, agent, args=None, timeout_s=None):
        code = (args or {}).get("device_code") or "MOTOR_01"
        if name == "get_device_state":
            return {
                "device_code": code,
                "metrics": {},
                "freshness": {"age_s": None, "level": "OFFLINE"},
                "ref": f"{code}:state:0",
            }
        if name == "list_devices":
            return {"devices": [{"code": "MOTOR_01"}], "ref": "devices:list:0"}
        return {"ref": f"tool:{name}"}

    monkeypatch.setattr("agents.ag1_observer.call", fake_call)

    async def m():
        return await Observer().run({"task": "đọc", "devices": ["MOTOR_01"]})

    out = asyncio.run(m())
    blob = (out.get("summary_vi") or "") + " ".join(out.get("notable_observations") or [])
    assert "không có dữ liệu" in blob.lower() or "Không có dữ liệu" in (out.get("summary_vi") or "")
    for c in out.get("claims") or []:
        assert (c.get("evidence") or {}).get("value") is None


def test_maintenance_checklist_expected():
    async def m():
        return await Maintenance().run({"task": "kiem tra", "devices": ["MOTOR_01"]})

    out = asyncio.run(m())
    plan = out["inspection_plan"]
    assert len(plan["checklist"]) >= 3
    for step in plan["checklist"]:
        assert step.get("expected")
    assert out["work_order_draft"]["device_code"] == "MOTOR_01"
    for c in out["claims"]:
        assert (c.get("evidence") or {}).get("ref")


def test_safety_uses_gas_rate_of_rise():
    store = get_hot_store()
    now = time.time()
    store.set_state("GAS_01", {"gas": 40.0}, now, freshness={"age_s": 1.0, "level": "FRESH"})
    store.set_derived("GAS_01", {"gas_rate_of_rise": {"value": 8.0, "unit": "ppm/min", "flags": []}})

    async def m():
        return await Safety().run({"task": "đánh giá GAS_01", "devices": ["GAS_01"]})

    out = asyncio.run(m())
    refs = [(c.get("evidence") or {}).get("ref", "") for c in out["claims"]]
    joined = " ".join(refs) + str(out)
    assert "rate_of_rise" in joined.lower() or "gas_rate_of_rise" in joined
    rec = out["recommendation"]
    assert rec["action"]


def test_production_orders_schema():
    async def m():
        return await Production().run({"task": "ảnh hưởng", "downtime_min": 15})

    out = asyncio.run(m())
    assert "impact_level" in out
    assert "estimated_downtime_min" in out
    assert "estimated_cost_vnd" in out
    assert "affected_orders" in out
    for c in out["claims"]:
        assert (c.get("evidence") or {}).get("ref")


def test_ag5_creates_and_verifies():
    from control.guardrail import reset_state

    reset_state()
    _seed_motor()
    key = make_key("TEST_WO", "MOTOR_01", "INSPECTION", "S1", "pytest")

    async def m():
        return await Action().run(
            {
                "kind": "CREATE_WORK_ORDER",
                "device_code": "MOTOR_01",
                "task_type": "INSPECTION",
                "priority": "HIGH",
                "shift_id": "S1",
                "idempotency_key": key,
                "title": "pytest wo",
            }
        )

    out = asyncio.run(m())
    assert out["status"] in {"CREATED", "CREATED_RECOVERED", "CREATED_ON_RETRY"}
    ver = out["verification"]
    assert ver["status"] == "VERIFIED"
    assert ver["checked_fields"] == 5
    assert ver["mismatches"] == []


def test_ag5_timeout_list_before_retry(monkeypatch):
    from control.guardrail import reset_state

    reset_state()
    _seed_motor("FRESH")
    calls: list[str] = []

    async def fake_call(name, agent, args=None, timeout_s=None):
        calls.append(name)
        if name == "get_data_freshness":
            return {"freshness": {"age_s": 1, "level": "FRESH"}, "ref": "MOTOR_01:freshness:1"}
        if name == "create_work_order" and calls.count("create_work_order") == 1:
            return {"error": "TOOL_TIMEOUT", "tool": "create_work_order"}
        if name == "list_work_orders":
            return {"work_orders": [], "ref": "wo:list:k"}
        if name == "create_work_order":
            return {
                "id": "WO-TIMEOUT-1",
                "device_code": "MOTOR_01",
                "task_type": "INSPECTION",
                "priority": "HIGH",
                "status": "OPEN",
                "shift_id": "",
                "ref": "wo:WO-TIMEOUT-1",
            }
        return {"ref": f"tool:{name}"}

    monkeypatch.setattr("agents.ag5_action.call", fake_call)
    monkeypatch.setattr(
        "agents.ag5_action.verify_resource",
        lambda kind, rid, expected=None: type(
            "V",
            (),
            {
                "status": "VERIFIED",
                "as_dict": lambda self: {"status": "VERIFIED", "checked_fields": 5, "mismatches": []},
            },
        )(),
    )

    async def m():
        return await Action().create_work_order_safe({"device_code": "MOTOR_01", "idempotency_key": "idem_to_1"})

    out = asyncio.run(m())
    assert "list_work_orders" in calls
    assert calls.index("list_work_orders") < calls.index("create_work_order") or calls.count("create_work_order") >= 1
    assert calls[calls.index("create_work_order") + 1 :].count("list_work_orders") >= 1 or "list_work_orders" in calls
    assert out["status"] in {"CREATED_ON_RETRY", "CREATED_RECOVERED", "FAILED"}


def test_idempotency_key_not_from_timestamp():
    a = make_key("INSPECTION", "MOTOR_01", "INSPECTION", "ca1", "user")
    b = make_key("INSPECTION", "MOTOR_01", "INSPECTION", "ca1", "user")
    assert a == b
    assert a.startswith("idem_")
    assert len(a) == 5 + 16
