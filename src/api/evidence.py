"""Resolve evidence.ref → HotStore / Factory API / reconstructed MQTT envelope."""

from __future__ import annotations

import time
from typing import Any
from urllib.parse import unquote

from common.devices import DeviceRegistry
from store.hot_store import get_hot_store

FACTORY_DEVICES = ("MOTOR_01", "LINE_01", "CONVEYOR_01", "PRESS_01", "GAS_01", "PROBE_01")


def _client():
    from fastapi.testclient import TestClient
    from factory_api.main import app

    return TestClient(app)


def get_evidence(ref: str) -> dict[str, Any]:
    ref = unquote(ref or "")
    if not ref:
        return {"error": "empty_ref", "ref": ref}
    store = get_hot_store()
    parts = ref.split(":")
    prefix = parts[0]

    if prefix in FACTORY_DEVICES or prefix in DeviceRegistry.from_path().devices:
        return _device_evidence(store, parts)

    if prefix in ("derived",) and len(parts) >= 2:
        code = parts[1]
        d = store.get_derived(code)
        return {
            "ref": ref,
            "kind": "derived",
            "device_code": code,
            "derived": d,
            "topic": f"factory/{code}/derived",
            "timestamp": time.time(),
            "payload": d,
        }

    if prefix in ("wo", "api") or prefix.startswith("WO"):
        return _factory_resource(ref, parts)

    cached = store.get_cache(f"mqtt:{ref}")
    if cached:
        return {"ref": ref, "kind": "cached", **(cached if isinstance(cached, dict) else {"payload": cached})}

    return {
        "ref": ref,
        "kind": "opaque",
        "topic": None,
        "timestamp": time.time(),
        "payload": {"note": "ref is not a device metric; no MQTT envelope"},
    }


def _device_evidence(store: Any, parts: list[str]) -> dict[str, Any]:
    import os

    code = parts[0]
    metric = parts[1] if len(parts) > 1 else "state"
    ts = float(parts[2]) if len(parts) > 2 else time.time()
    st = store.get_state(code) or {}
    value = None
    unit = ""
    spec = DeviceRegistry.from_path().get(code)
    if spec and metric in spec.metrics:
        unit = spec.metrics[metric].unit
    if metric not in ("state", "freshness", "history"):
        value = store.get_at(code, metric, ts)
        if value is None:
            value = (st.get("metrics") or {}).get(metric)
    event_time = float(st.get("ts") or ts)
    ingest_ts = time.time()
    lag_ms = max(0, int((ingest_ts - event_time) * 1000)) if event_time else 0
    flags = st.get("quality_flags") or (st.get("freshness") or {}).get("flags") or []
    topic = os.environ.get("BTC_MQTT_TOPIC", "hackathon/khtn/test/telemetry")
    payload = {
        "device": {"id": code},
        "device_code": code,
        "device_type": spec.type if spec else "",
        "ts": ts,
        "event_time": event_time,
        "ingest_ts": ingest_ts,
        "data": st.get("metrics") or {},
        "metric": metric,
        "value": value,
        "unit": unit,
        "freshness": st.get("freshness") or {},
        "quality_flags": flags,
    }
    return {
        "ref": ":".join(parts),
        "kind": "mqtt",
        "device_code": code,
        "metric": metric,
        "value": value,
        "unit": unit,
        "timestamp": ts,
        "event_time": event_time,
        "ingest_ts": ingest_ts,
        "lag_ms": lag_ms,
        "topic": topic,
        "quality_ok": not flags,
        "quality_flags": flags,
        "payload": payload,
    }
    code = parts[0]
    metric = parts[1] if len(parts) > 1 else "state"
    ts = float(parts[2]) if len(parts) > 2 else time.time()
    st = store.get_state(code) or {}
    value = None
    if metric not in ("state", "freshness", "history"):
        value = store.get_at(code, metric, ts)
        if value is None:
            value = (st.get("metrics") or {}).get(metric)
    payload = {
        "device_code": code,
        "device_type": DeviceRegistry.from_path().get(code).type if DeviceRegistry.from_path().get(code) else "",
        "ts": ts,
        "event_time": st.get("ts") or ts,
        "data": st.get("metrics") or {},
        "metric": metric,
        "value": value,
        "freshness": st.get("freshness") or {},
    }
    return {
        "ref": ":".join(parts),
        "kind": "mqtt",
        "device_code": code,
        "metric": metric,
        "value": value,
        "timestamp": ts,
        "topic": f"factory/{code}",
        "payload": payload,
    }


def _factory_resource(ref: str, parts: list[str]) -> dict[str, Any]:
    rid = parts[-1]
    path = None
    if "work-orders" in ref or parts[0] == "wo" or rid.startswith("WO"):
        path = f"/work-orders/{rid}"
    elif "incidents" in ref or rid.startswith("INC"):
        path = f"/incidents/{rid}"
    elif "approvals" in ref or rid.startswith("APR"):
        path = f"/approvals/{rid}"
    elif "reports" in ref or rid.startswith("RPT"):
        path = f"/reports/{rid}"
    if not path:
        return {"ref": ref, "kind": "api", "payload": None}
    r = _client().get(path)
    data = r.json() if r.content else {}
    return {
        "ref": ref,
        "kind": "api",
        "http_status": r.status_code,
        "timestamp": time.time(),
        "topic": f"factory-api{path}",
        "payload": data,
    }
