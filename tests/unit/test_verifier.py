"""Claim and resource verification against HotStore / Factory API."""

from __future__ import annotations

import time

from control.approval import create_approval_request, decide_approval, escalate_if_timeout, get_approval
from control.verifier import verify_claims, verify_resource
from store.hot_store import get_hot_store


def test_verify_claims_catches_fabrication():
    get_hot_store().append_series("MOTOR_01", "vibration", 1786630262.0, 2.1)
    get_hot_store().set_state("MOTOR_01", {"vibration": 2.1}, 1786630262.0)
    bad = [
        {
            "statement": "MOTOR_01 rung 99.9 mm/s",
            "evidence": {
                "type": "device_state",
                "ref": "MOTOR_01:vibration:1786630262",
                "value": 99.9,
            },
        }
    ]
    errs = verify_claims(bad)
    assert errs, "verifier KHÔNG bắt được claim sai"


def test_verify_claims_ok_when_matches():
    ts = time.time()
    get_hot_store().append_series("MOTOR_01", "vibration", ts, 2.1)
    ok = [
        {
            "statement": "MOTOR_01 rung 2.1",
            "evidence": {"ref": f"MOTOR_01:vibration:{int(ts)}", "value": 2.1, "ts": ts},
        }
    ]
    assert verify_claims(ok) == []


def test_verify_claims_missing_ref():
    errs = verify_claims([{"statement": "x", "evidence": {}}])
    assert errs


def test_verify_resource_work_order():
    from fastapi.testclient import TestClient
    from factory_api.main import app

    c = TestClient(app)
    r = c.post(
        "/work-orders",
        json={"device_code": "MOTOR_01", "task_type": "INSPECTION", "priority": "HIGH", "status": "OPEN", "shift_id": "S1"},
        headers={"Idempotency-Key": "idem_ver_wo_1"},
    )
    wid = r.json()["id"]
    ver = verify_resource(
        "work_order",
        wid,
        {"device_code": "MOTOR_01", "task_type": "INSPECTION", "priority": "HIGH", "status": "OPEN", "shift_id": "S1"},
    )
    assert ver.status == "VERIFIED"
    assert ver.checked_fields == 5
    assert ver.mismatches == []
    missing = verify_resource("work_order", "WO-NOPE", {"device_code": "MOTOR_01"})
    assert missing.status == "NOT_FOUND"
    mismatch = verify_resource("work_order", wid, {"device_code": "GAS_01", "task_type": "INSPECTION", "priority": "HIGH", "status": "OPEN", "shift_id": "S1"})
    assert mismatch.status == "MISMATCH"


def test_approval_create_decide_timeout():
    rec = create_approval_request("STOP_PRODUCTION_LINE", "gas rising", options=[{"name": "A"}], requested_by="test")
    aid = rec["approval_id"]
    assert aid
    row = get_approval(aid)
    assert row and row["status"] == "PENDING"
    decided = decide_approval(aid, "APPROVED", by="shift_manager")
    assert decided["status"] == "APPROVED"
    rec2 = create_approval_request("VENTILATE_AREA", "stale", requested_by="test2")
    aid2 = rec2["approval_id"]
    escalated = escalate_if_timeout(aid2, timeout_s=0.0, now=time.time() + 10)
    assert escalated and (escalated.get("escalated") or escalated.get("status") == "ESCALATED")
