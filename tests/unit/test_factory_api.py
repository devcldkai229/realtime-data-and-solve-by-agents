"""Factory Tool API: idempotency, chaos, seed GET endpoints."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from factory_api.main import CHAOS, app, db
from factory_api.seed import seed


@pytest.fixture(autouse=True)
def _reset_db():
    db.reset()
    seed(db)
    CHAOS.clear()
    yield
    CHAOS.clear()


@pytest.fixture
def client():
    return TestClient(app)


def test_idempotent_work_order(client: TestClient):
    payload = {"device_code": "MOTOR_01", "task_type": "INSPECTION", "priority": "HIGH", "title": "test"}
    r1 = client.post("/work-orders", json=payload, headers={"Idempotency-Key": "idem_test_1"})
    r2 = client.post("/work-orders", json=payload, headers={"Idempotency-Key": "idem_test_1"})
    assert r1.status_code == 201
    assert r2.status_code == 200
    assert r1.json()["id"] == r2.json()["id"]
    assert r2.headers.get("Idempotent-Replay") == "true"
    listed = client.get("/work-orders", params={"device_code": "MOTOR_01"}).json()
    assert len(listed) == 1
    by_key = client.get("/work-orders", params={"idempotency_key": "idem_test_1"}).json()
    assert len(by_key) == 1


def test_missing_idempotency_key(client: TestClient):
    r = client.post("/work-orders", json={"device_code": "MOTOR_01", "task_type": "INSPECTION"})
    assert r.status_code == 400


def test_chaos_error(client: TestClient):
    client.post("/admin/chaos", json={"target": "create_work_order", "mode": "error", "duration_s": 30})
    r = client.post(
        "/work-orders",
        json={"device_code": "LINE_01", "task_type": "INSPECTION"},
        headers={"Idempotency-Key": "idem_chaos_err"},
    )
    assert r.status_code == 500
    client.delete("/admin/chaos")
    r2 = client.post(
        "/work-orders",
        json={"device_code": "LINE_01", "task_type": "INSPECTION"},
        headers={"Idempotency-Key": "idem_chaos_ok"},
    )
    assert r2.status_code == 201


def test_chaos_timeout_delay(client: TestClient):
    client.post(
        "/admin/chaos",
        json={"target": "create_work_order", "mode": "timeout", "duration_s": 10, "delay_s": 0.05},
    )
    r = client.post(
        "/work-orders",
        json={"device_code": "LINE_01", "task_type": "INSPECTION"},
        headers={"Idempotency-Key": "idem_chaos_to"},
    )
    assert r.status_code == 201
    assert client.get("/admin/chaos").json()["create_work_order"]["mode"] == "timeout"
    client.delete("/admin/chaos")
    assert client.get("/admin/chaos").json() == {}


def test_seeded_get_endpoints_alive(client: TestClient):
    paths = [
        "/devices",
        "/work-orders",
        "/incidents",
        "/approvals",
        "/shift-schedule",
        "/production-orders",
        "/inventory/parts",
        "/devices/MOTOR_01/maintenance-history",
    ]
    for p in paths:
        r = client.get(p)
        assert r.status_code == 200, p
    devices = client.get("/devices").json()
    assert len(devices) == 6
    hist = client.get("/devices/MOTOR_01/maintenance-history").json()
    assert len(hist) >= 3
    parts = client.get("/inventory/parts", params={"device": "MOTOR_01"}).json()
    assert parts
    manuals = client.get("/manuals/search", params={"q": "rung ISO"}).json()
    assert manuals
    assert manuals[0]["score"] >= 0


def test_approval_flow(client: TestClient):
    r = client.post(
        "/approvals",
        json={"action": "STOP_PRODUCTION_LINE", "rationale": "gas rising"},
        headers={"Idempotency-Key": "idem_ap_1"},
    )
    assert r.status_code == 201
    aid = r.json()["id"]
    d = client.post(f"/approvals/{aid}/decide", json={"decision": "APPROVED", "by": "shift_manager"})
    assert d.json()["status"] == "APPROVED"
