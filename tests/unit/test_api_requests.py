"""API request/evidence/devices endpoints."""

from __future__ import annotations

import time

from fastapi.testclient import TestClient

from api.main import app
from store.hot_store import get_hot_store


def test_devices_and_evidence():
    get_hot_store().set_state("MOTOR_01", {"vibration": 2.1}, time.time(), freshness={"age_s": 1, "level": "FRESH"})
    get_hot_store().append_series("MOTOR_01", "vibration", 1786630262.0, 2.1)
    c = TestClient(app)
    rows = c.get("/devices").json()
    codes = {r["code"] for r in rows}
    assert "MOTOR_01" in codes
    ev = c.get("/evidence/MOTOR_01:vibration:1786630262").json()
    assert ev.get("topic")
    assert ev.get("payload")
    assert ev.get("timestamp")


def test_submit_request_inspection():
    c = TestClient(app)
    r = c.post("/requests", json={"text": "Hãy chuẩn bị kế hoạch kiểm tra MOTOR_01 trước ca sản xuất tiếp theo"})
    assert r.status_code == 200
    rid = r.json()["id"]
    rec = c.get(f"/requests/{rid}").json()
    assert rec["id"] == rid
    # background task may still be running
    assert rec["status"] in ("RUNNING", "DONE", "BUDGET_EXCEEDED", "ERROR")
