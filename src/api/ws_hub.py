"""WebSocket hub: 1 Hz Redis HASH, subscribe filter, pub/sub alerts, backpressure."""

from __future__ import annotations

import asyncio
import json
import logging
import time
from dataclasses import dataclass, field
from typing import Any

from fastapi import WebSocket, WebSocketDisconnect

from api import state_store

log = logging.getLogger("api.ws")
MAX_BUFFER = 1_000_000
TICK_S = 1.0

_last_sent: dict[int, dict[str, Any]] = {}


@dataclass
class Client:
    ws: WebSocket
    subscribe: set[str] = field(default_factory=set)
    queued: int = 0
    dropped: int = 0
    alive: bool = True


_AUTO_SENSOR: dict[str, float] = {}


async def maybe_auto_sensor_loss() -> None:
    """Path A: after ~40s STALE, submit SENSOR_LOSS once per device."""
    try:
        from agents.orchestrator import ORCH

        now = time.time()
        for row in factory_devices():
            code = str(row.get("code") or "")
            fr = row.get("freshness") or {}
            level = str(fr.get("level") or "")
            age = float(fr.get("age_s") or 0.0)
            if level not in ("STALE", "OFFLINE") or age < 40.0:
                continue
            if code in _AUTO_SENSOR and now - _AUTO_SENSOR[code] < 600:
                continue
            running = any(str(r.get("status")) == "RUNNING" for r in ORCH.requests.values())
            if running:
                continue
            text = f"{code} không có dữ liệu, đánh giá tình hình dây chuyền và đề xuất xử lý."
            _AUTO_SENSOR[code] = now
            await ORCH.submit(text, request_id=f"req-auto-sensor-{code}-{int(now)}")
            await emit_event(
                "agent.request.auto",
                {"device": code, "reason": "STALE>=40s", "last_ts": row.get("ts"), "freshness": fr},
            )
    except Exception as e:
        log.debug("auto sensor_loss skipped: %s", e)


CLIENTS: list[Client] = []
TELEMETRY: list[Client] = []
EVENTS: list[Client] = []
_HUB_TASKS: list[asyncio.Task] = []


def should_drop(queued: int, payload_len: int, limit: int = MAX_BUFFER) -> bool:
    return queued + payload_len > limit


def _delta(cid: int, row: dict[str, Any]) -> dict[str, Any]:
    prev = _last_sent.get(cid) or {}
    out = {k: v for k, v in row.items() if prev.get(k) != v}
    _last_sent[cid] = dict(row)
    if "entity_id" in row:
        out["entity_id"] = row["entity_id"]
    out["ts"] = row.get("ts")
    return out


async def _send(c: Client, obj: dict[str, Any]) -> None:
    raw = json.dumps(obj, default=str)
    n = len(raw.encode())
    if should_drop(c.queued, n):
        c.dropped += 1
        return
    c.queued += n
    try:
        await c.ws.send_text(raw)
    except Exception:
        c.alive = False
    finally:
        c.queued = max(0, c.queued - n)


def emit_event_soon(kind: str, payload: dict[str, Any]) -> None:
    try:
        from agents.ctx import CURRENT_REQUEST_ID

        if payload.get("request_id") is None:
            payload = {**payload, "request_id": CURRENT_REQUEST_ID.get()}
    except Exception:
        pass
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        return
    loop.create_task(emit_event(kind, payload))


def factory_devices() -> list[dict[str, Any]]:
    try:
        from common.devices import DeviceRegistry
        from store.hot_store import get_hot_store

        hot = get_hot_store()
        out = []
        for code, spec in DeviceRegistry.from_path().devices.items():
            st = hot.get_state(code) or {}
            fr = st.get("freshness") or {}
            out.append(
                {
                    "code": code,
                    "entity_id": code,
                    "name_vi": spec.name_vi,
                    "type": spec.type,
                    "criticality": spec.criticality,
                    "related_devices": spec.related_devices,
                    "metrics": st.get("metrics") or {},
                    "freshness": fr if fr else {"level": "OFFLINE", "age_s": None},
                    "ts": st.get("ts"),
                }
            )
        return out
    except Exception as e:
        log.debug("factory devices skipped: %s", e)
        return []


async def broadcast_tick() -> None:
    snap = state_store.snapshot()
    live_farm = [c for c in CLIENTS if c.alive]
    if live_farm:
        async def one_farm(c: Client) -> None:
            ids = c.subscribe or set(snap)
            payload = {
                "type": "tick",
                "states": [_delta(id(c.ws), snap[i]) for i in ids if i in snap],
            }
            await _send(c, payload)

        await asyncio.gather(*(one_farm(c) for c in live_farm), return_exceptions=True)
    CLIENTS[:] = [c for c in CLIENTS if c.alive]

    live_tel = [c for c in TELEMETRY if c.alive]
    if live_tel:
        from api.factory_snapshot import telemetry_frame

        cache: dict[tuple[str, ...], dict] = {}

        async def one_tel(c: Client) -> None:
            key = tuple(sorted(c.subscribe))
            if key not in cache:
                cache[key] = telemetry_frame(c.subscribe)
            await _send(c, cache[key])

        await asyncio.gather(*(one_tel(c) for c in live_tel), return_exceptions=True)
    TELEMETRY[:] = [c for c in TELEMETRY if c.alive]


async def emit_event(kind: str, payload: dict[str, Any]) -> None:
    msg = {"type": kind, **payload}
    targets = [c for c in list(CLIENTS) + list(EVENTS) if c.alive]
    await asyncio.gather(*(_send(c, msg) for c in targets), return_exceptions=True)


_TICK_N = 0


async def _loop() -> None:
    global _TICK_N
    while True:
        try:
            state_store.seed_and_tick()
            await broadcast_tick()
            _TICK_N += 1
            if _TICK_N % 5 == 0:
                await maybe_auto_sensor_loss()
        except Exception as e:
            log.warning("tick: %s", e)
        await asyncio.sleep(TICK_S)


async def _pubsub() -> None:
    r = state_store._r()
    if r is None:
        return
    try:
        pub = r.pubsub()
        pub.subscribe(state_store.ALERT_CH, state_store.DECISION_CH)
        while True:
            msg = await asyncio.to_thread(
                pub.get_message, ignore_subscribe_messages=True, timeout=0.2
            )
            if msg and msg.get("data"):
                try:
                    data = json.loads(msg["data"])
                except Exception:
                    data = {"raw": msg["data"]}
                ch = msg.get("channel") or ""
                kind = "alert" if "alert" in str(ch) else "decision"
                await emit_event(kind, data)
            await asyncio.sleep(0.05)
    except Exception as e:
        log.warning("pubsub stopped: %s", e)


def start_hub() -> None:
    loop = asyncio.get_running_loop()
    _HUB_TASKS.append(loop.create_task(_loop()))
    _HUB_TASKS.append(loop.create_task(_pubsub()))


async def _serve(ws: WebSocket, bucket: list[Client]) -> None:
    await ws.accept()
    c = Client(ws=ws)
    bucket.append(c)
    try:
        while True:
            raw = await ws.receive_text()
            try:
                msg = json.loads(raw)
            except json.JSONDecodeError:
                continue
            if "subscribe" in msg:
                c.subscribe = {str(x) for x in (msg.get("subscribe") or [])}
    except WebSocketDisconnect:
        c.alive = False
    except Exception:
        c.alive = False
    finally:
        if c in bucket:
            bucket.remove(c)


async def websocket_endpoint(ws: WebSocket) -> None:
    await _serve(ws, CLIENTS)


async def websocket_telemetry(ws: WebSocket) -> None:
    await _serve(ws, TELEMETRY)


async def websocket_events(ws: WebSocket) -> None:
    await _serve(ws, EVENTS)
