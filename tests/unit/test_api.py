"""REST API tests. WS hub disabled unless needed."""

from __future__ import annotations

import os

os.environ["SEAL_ENABLE_WS_HUB"] = "0"

from fastapi.testclient import TestClient

from api.main import app

SECRET_RE = ("AIza", "sk-", "ASIA", "AKIA", "api_key")


def test_health_and_core_endpoints() -> None:
    with TestClient(app) as c:
        for path in ("/health", "/ops/status", "/entities", "/incidents", "/ai/status"):
            r = c.get(path)
            assert r.status_code == 200, path


def test_ai_status_no_secrets() -> None:
    with TestClient(app) as c:
        body = c.get("/ai/status").text
        low = body.lower()
        assert "ag2" in low and "ag3" in low
        for s in SECRET_RE:
            assert s.lower() not in low


def test_ops_metrics_prom_and_json() -> None:
    with TestClient(app) as c:
        p = c.get("/ops/metrics")
        assert p.status_code == 200
        j = c.get("/ops/metrics", params={"format": "json"})
        assert j.status_code == 200
        assert "router_depth" in j.json()


def test_incident_evidence_and_trace() -> None:
    with TestClient(app) as c:
        rows = c.get("/incidents").json()
        assert rows
        iid = rows[0]["id"]
        ev = c.get(f"/incidents/{iid}/evidence").json()
        assert ev.get("refs") or ev.get("explanation")
        tr = c.get(f"/incidents/{iid}/agent-trace").json()
        assert isinstance(tr.get("turns"), list)
        assert len(tr["turns"]) >= 1


def test_hitl_approve_reject() -> None:
    with TestClient(app) as c:
        rows = c.get("/incidents").json()
        acts = rows[0].get("actions") or []
        aid = (acts[0].get("action_id") if acts else "SEND_ALERT")
        a = c.post(f"/actions/{aid}/approve")
        assert a.status_code == 200
        assert a.json()["status"] == "APPROVED"
        r = c.post(f"/actions/{aid}/reject")
        assert r.json()["status"] == "REJECTED"


def test_frontend_source_has_no_secrets() -> None:
    from pathlib import Path

    root = Path("web/src")
    blob = ""
    for p in root.rglob("*"):
        if p.suffix in {".ts", ".tsx", ".css", ".html"}:
            blob += p.read_text(encoding="utf-8", errors="ignore")
    for s in SECRET_RE:
        assert s not in blob


def test_series_demo() -> None:
    with TestClient(app) as c:
        pts = c.get("/entities/farm-1/series", params={"signal": "temp_c"}).json()
        assert len(pts) > 10
