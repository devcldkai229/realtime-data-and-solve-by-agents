"""Factory Tool API — idempotency, verification reads, chaos. Port 8100."""

from __future__ import annotations

import asyncio
import math
import os
import re
import time
from typing import Any

from fastapi import FastAPI, Header, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from common.devices import DeviceRegistry
from factory_api.db import FactoryDB
from factory_api.seed import seed
from store.hot_store import get_hot_store

db = FactoryDB.from_env()
seed(db)
devices = DeviceRegistry.from_path(os.environ.get("DEVICES_PATH", "domain_pack/devices.yaml"))
hot = get_hot_store()

CHAOS: dict[str, dict[str, Any]] = {}
ROUTE_TARGETS = {
    "create_work_order": ("POST", "/work-orders"),
    "create_incident": ("POST", "/incidents"),
    "create_approval": ("POST", "/approvals"),
    "create_notification": ("POST", "/notifications"),
    "create_report": ("POST", "/reports"),
}

app = FastAPI(title="SEAL Factory Tool API")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


def _norm_path(path: str) -> str:
    return path.rstrip("/") or "/"


@app.middleware("http")
async def chaos_middleware(request: Request, call_next):
    path = _norm_path(request.url.path)
    method = request.method.upper()
    now = time.time()
    for target, rule in list(CHAOS.items()):
        if time.time() >= float(rule.get("until") or 0):
            continue
        mapped = ROUTE_TARGETS.get(target)
        if mapped and mapped[0] == method and _norm_path(mapped[1]) == path:
            mode = rule.get("mode")
            if mode == "timeout":
                await asyncio.sleep(float(rule.get("delay_s") or 30))
            elif mode == "error":
                return JSONResponse({"error": "internal"}, status_code=500)
            elif mode == "slow":
                await asyncio.sleep(float(rule.get("delay_s") or 5))
        _ = now
    return await call_next(request)


def _require_idem(key: str | None) -> str:
    if not key:
        raise HTTPException(400, "Idempotency-Key header required")
    return key


def _create(table: str, prefix: str, idem: str, body: dict[str, Any], who: str = "api") -> JSONResponse:
    existing = db.get_by_idem(table, idem)
    if existing:
        return JSONResponse(existing, status_code=200, headers={"Idempotent-Replay": "true"})
    rid = db.next_id(prefix)
    row = {"id": rid, "idempotency_key": idem, "created_at": time.time(), **body}
    saved = db.insert(table, row)
    db.audit(who, f"create_{table}", rid, idem, "created")
    return JSONResponse(saved, status_code=201)


@app.get("/")
def root() -> dict[str, Any]:
    return {
        "service": "SEAL Factory Tool API",
        "health": "/health",
        "docs": "/docs",
        "endpoints": [
            "GET /devices",
            "GET /devices/{code}/derived",
            "GET /devices/{code}/maintenance-history",
            "GET|POST /work-orders",
            "GET|POST /incidents",
            "GET|POST /approvals",
            "POST /approvals/{id}/decide",
            "POST /notifications",
            "POST /reports",
            "GET /inventory/parts",
            "GET /shift-schedule",
            "GET /production-orders",
            "GET /manuals/search?q=",
            "GET|POST|DELETE /admin/chaos",
        ],
    }


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.post("/work-orders")
def create_work_order(
    body: dict[str, Any],
    idempotency_key: str | None = Header(None, alias="Idempotency-Key"),
):
    key = _require_idem(idempotency_key)
    payload = {
        "device_code": body.get("device_code") or "",
        "task_type": body.get("task_type") or "INSPECTION",
        "priority": body.get("priority") or "MEDIUM",
        "status": body.get("status") or "OPEN",
        "title": body.get("title") or "",
        "description": body.get("description") or "",
        "checklist": body.get("checklist") or [],
        "evidence": body.get("evidence") or [],
        "estimated_duration_min": body.get("estimated_duration_min"),
        "required_parts": body.get("required_parts") or [],
        "shift_id": body.get("shift_id"),
        "requested_by": body.get("requested_by") or "api",
        "approved_by": body.get("approved_by"),
        "verification": body.get("verification"),
    }
    if not payload["device_code"]:
        raise HTTPException(400, "device_code required")
    return _create("work_orders", "WO", key, payload)


@app.get("/work-orders")
def list_work_orders(
    device_code: str | None = None,
    status: str | None = None,
    idempotency_key: str | None = None,
):
    if idempotency_key:
        row = db.get_by_idem("work_orders", idempotency_key)
        return [row] if row else []
    where: dict[str, Any] = {}
    if device_code:
        where["device_code"] = device_code
    if status:
        where["status"] = status
    return db.list_rows("work_orders", where or None)


@app.get("/work-orders/{wid}")
def get_work_order(wid: str):
    row = db.get_by_id("work_orders", wid)
    if not row:
        raise HTTPException(404, "not found")
    return row


@app.patch("/work-orders/{wid}")
def patch_work_order(wid: str, body: dict[str, Any]):
    allowed = {k: body[k] for k in ("status", "approved_by", "verification", "title", "description") if k in body}
    row = db.update("work_orders", wid, allowed)
    if not row:
        raise HTTPException(404, "not found")
    db.audit("api", "patch_work_orders", wid, None, "updated")
    return row


@app.post("/incidents")
def create_incident(body: dict[str, Any], idempotency_key: str | None = Header(None, alias="Idempotency-Key")):
    key = _require_idem(idempotency_key)
    payload = {
        "device_code": body.get("device_code"),
        "severity": body.get("severity") or "MEDIUM",
        "status": body.get("status") or "OPEN",
        "title": body.get("title") or "",
        "description": body.get("description") or "",
        "evidence": body.get("evidence") or [],
    }
    return _create("incidents", "INC", key, payload)


@app.get("/incidents")
def list_incidents():
    return db.list_rows("incidents")


@app.get("/incidents/{iid}")
def get_incident(iid: str):
    row = db.get_by_id("incidents", iid)
    if not row:
        raise HTTPException(404, "not found")
    return row


@app.post("/approvals")
def create_approval(body: dict[str, Any], idempotency_key: str | None = Header(None, alias="Idempotency-Key")):
    key = _require_idem(idempotency_key)
    payload = {
        "action": body.get("action") or "",
        "rationale": body.get("rationale") or "",
        "options": body.get("options") or [],
        "status": "PENDING",
        "requested_by": body.get("requested_by") or "api",
        "decided_by": None,
        "decision": None,
        "decided_at": None,
    }
    return _create("approvals", "APR", key, payload)


@app.get("/approvals")
def list_approvals():
    return db.list_rows("approvals")


@app.get("/approvals/{aid}")
def get_approval(aid: str):
    row = db.get_by_id("approvals", aid)
    if not row:
        raise HTTPException(404, "not found")
    return row


@app.post("/approvals/{aid}/decide")
def decide_approval(aid: str, body: dict[str, Any]):
    row = db.get_by_id("approvals", aid)
    if not row:
        raise HTTPException(404, "not found")
    decision = (body.get("decision") or body.get("status") or "APPROVED").upper()
    updated = db.update(
        "approvals",
        aid,
        {
            "status": decision,
            "decision": decision,
            "decided_by": body.get("by") or body.get("decided_by") or "shift_manager",
            "decided_at": time.time(),
        },
    )
    db.audit("shift_manager", "decide_approval", aid, None, decision)
    return updated


@app.post("/notifications")
def create_notification(body: dict[str, Any], idempotency_key: str | None = Header(None, alias="Idempotency-Key")):
    key = _require_idem(idempotency_key)
    payload = {
        "channel": body.get("channel") or "ops",
        "recipient": body.get("recipient") or "shift",
        "title": body.get("title") or "",
        "body": body.get("body") or "",
    }
    return _create("notifications", "NTF", key, payload)


@app.post("/reports")
def create_report(body: dict[str, Any], idempotency_key: str | None = Header(None, alias="Idempotency-Key")):
    key = _require_idem(idempotency_key)
    payload = {
        "title": body.get("title") or "",
        "body": body.get("body") or "",
        "related_ids": body.get("related_ids") or [],
    }
    return _create("reports", "RPT", key, payload)


@app.get("/reports/{rid}")
def get_report(rid: str):
    row = db.get_by_id("reports", rid)
    if not row:
        raise HTTPException(404, "not found")
    return row


@app.get("/devices")
def list_devices():
    out = []
    for code, spec in devices.devices.items():
        st = hot.get_state(code)
        out.append(
            {
                "code": code,
                "name_vi": spec.name_vi,
                "type": spec.type,
                "criticality": spec.criticality,
                "related_devices": spec.related_devices,
                "metrics": st.get("metrics") or {},
                "freshness": st.get("freshness") or {"level": "OFFLINE", "age_s": None},
            }
        )
    return out


@app.get("/devices/{code}/derived")
def device_derived(code: str):
    return hot.get_derived(code)


@app.get("/devices/{code}/maintenance-history")
def maintenance_history(code: str):
    return db.list_rows("maintenance_history", {"device_code": code})


@app.get("/inventory/parts")
def inventory_parts(device: str | None = None):
    return db.list_rows("spare_parts", {"device_code": device} if device else None)


@app.get("/shift-schedule")
def shift_schedule():
    return db.list_rows("shift_schedule")


@app.get("/production-orders")
def production_orders():
    return db.list_rows("production_orders")


def _bm25(query: str, docs: list[dict[str, Any]], k1: float = 1.5, b: float = 0.75) -> list[dict[str, Any]]:
    toks = [t.lower() for t in re.findall(r"\w+", query) if t.strip()]
    if not toks:
        return docs[:8]
    bodies = [(d.get("title") or "") + " " + (d.get("body") or "") for d in docs]
    tokenized = [re.findall(r"\w+", b.lower()) for b in bodies]
    n = len(tokenized)
    avgdl = sum(len(t) for t in tokenized) / n if n else 1.0
    df: dict[str, int] = {}
    for tok in toks:
        df[tok] = sum(1 for doc in tokenized if tok in doc)
    scored = []
    for d, words in zip(docs, tokenized):
        dl = len(words) or 1
        tfmap: dict[str, int] = {}
        for w in words:
            tfmap[w] = tfmap.get(w, 0) + 1
        score = 0.0
        for tok in toks:
            tf = tfmap.get(tok, 0)
            if tf == 0:
                continue
            idf = math.log(1 + (n - df[tok] + 0.5) / (df[tok] + 0.5))
            score += idf * (tf * (k1 + 1)) / (tf + k1 * (1 - b + b * dl / avgdl))
        item = dict(d)
        item["score"] = score
        scored.append(item)
    scored.sort(key=lambda x: x["score"], reverse=True)
    return [x for x in scored if x["score"] > 0] or scored[:5]


@app.get("/manuals/search")
def manuals_search(q: str = Query("")):
    docs = db.list_rows("manuals")
    return _bm25(q, docs)


@app.post("/admin/chaos")
def set_chaos(body: dict[str, Any]):
    target = body.get("target") or "create_work_order"
    mode = body.get("mode") or "timeout"
    duration_s = float(body.get("duration_s") or 30)
    CHAOS[target] = {
        "mode": mode,
        "until": time.time() + duration_s,
        "delay_s": float(body.get("delay_s") or (30 if mode == "timeout" else 5)),
    }
    return {"ok": True, "chaos": CHAOS}


@app.get("/admin/chaos")
def get_chaos():
    return CHAOS


@app.delete("/admin/chaos")
def clear_chaos():
    CHAOS.clear()
    return {"ok": True}


def main() -> None:
    import uvicorn

    uvicorn.run("factory_api.main:app", host="0.0.0.0", port=int(os.environ.get("FACTORY_API_PORT", "8100")), reload=False)


if __name__ == "__main__":
    main()
