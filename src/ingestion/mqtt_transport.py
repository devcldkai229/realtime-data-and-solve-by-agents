"""Shared MQTT client setup: TCP, TLS, WebSocket. No payload parsing."""

from __future__ import annotations

import logging
import os
import ssl
import threading
import time
from typing import Any

log = logging.getLogger("mqtt_transport")


def load_dotenv(path: str = ".env") -> None:
    if not os.path.isfile(path):
        return
    with open(path, encoding="utf-8") as f:
        for raw in f:
            line = raw.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, _, val = line.partition("=")
            key = key.strip()
            val = val.strip().strip('"').strip("'")
            if key and key not in os.environ:
                os.environ[key] = val


def _truthy(name: str) -> bool:
    return os.environ.get(name, "") in ("1", "true", "TRUE", "yes", "YES")


def mqtt_kwargs(client_id: str, *, clean_session: bool, transport: str | None) -> dict[str, Any]:
    import paho.mqtt.client as mqtt

    kwargs: dict[str, Any] = {"client_id": client_id, "clean_session": clean_session}
    if hasattr(mqtt, "CallbackAPIVersion"):
        kwargs["callback_api_version"] = mqtt.CallbackAPIVersion.VERSION1
    if transport:
        kwargs["transport"] = transport
    return kwargs


def apply_auth_and_tls(
    client: Any,
    *,
    tls: bool,
    ws_path: str | None = None,
) -> None:
    user = os.environ.get("BTC_USER") or os.environ.get("BTC_MQTT_USERNAME") or None
    password = os.environ.get("BTC_PASS") or os.environ.get("BTC_MQTT_PASSWORD") or None
    if user:
        client.username_pw_set(user, password)
    if tls:
        insecure = _truthy("BTC_MQTT_TLS_INSECURE")
        client.tls_set(cert_reqs=ssl.CERT_NONE if insecure else ssl.CERT_REQUIRED)
        if insecure:
            client.tls_insecure_set(True)
    if ws_path is not None:
        client.ws_set_options(path=ws_path)


def env_transport() -> dict[str, Any]:
    """Resolved transport from env after probe (or defaults)."""
    ws = _truthy("BTC_MQTT_WS")
    tls = _truthy("BTC_MQTT_TLS") or ws
    path = os.environ.get("BTC_MQTT_WS_PATH") or "/mqtt"
    return {
        "tls": tls,
        "transport": "websockets" if ws else None,
        "ws_path": path if ws else None,
    }


def build_client(client_id: str, *, clean_session: bool = False, override: dict[str, Any] | None = None) -> Any:
    import paho.mqtt.client as mqtt

    cfg = override or env_transport()
    client = mqtt.Client(**mqtt_kwargs(client_id, clean_session=clean_session, transport=cfg.get("transport")))
    apply_auth_and_tls(client, tls=bool(cfg.get("tls")), ws_path=cfg.get("ws_path"))
    return client


def probe_one(
    host: str,
    port: int,
    *,
    tls: bool,
    transport: str | None,
    ws_path: str | None,
    timeout_s: float = 8.0,
) -> tuple[bool, str]:
    import paho.mqtt.client as mqtt

    label = f"tcp tls={tls} ws={transport} path={ws_path}"
    done = threading.Event()
    result: dict[str, Any] = {"ok": False, "detail": "timeout"}

    try:
        client = mqtt.Client(
            **mqtt_kwargs(f"seal-probe-{int(time.time()*1000)%100000}", clean_session=True, transport=transport)
        )
        apply_auth_and_tls(client, tls=tls, ws_path=ws_path)

        def _on_connect(_c, _u, _flags, rc, properties=None):
            result["ok"] = rc == 0
            result["detail"] = f"CONNACK rc={rc}"
            done.set()

        client.on_connect = _on_connect
        client.connect_async(host, port, keepalive=20)
        client.loop_start()
        done.wait(timeout_s)
        try:
            client.loop_stop()
            client.disconnect()
        except Exception:
            pass
        if not done.is_set():
            return False, f"{label}: timeout {timeout_s}s"
        return bool(result["ok"]), f"{label}: {result['detail']}"
    except Exception as e:
        return False, f"{label}: {type(e).__name__}: {e}"


def persist_transport_env(winner: dict[str, Any], path: str = ".env") -> None:
    """Write BTC_MQTT_TLS / BTC_MQTT_WS / BTC_MQTT_WS_PATH. Never writes BTC_PASS."""
    ws = winner.get("transport") == "websockets"
    tls = bool(winner.get("tls")) or ws
    updates = {
        "BTC_MQTT_TLS": "1" if tls else "0",
        "BTC_MQTT_WS": "1" if ws else "0",
        "BTC_MQTT_WS_PATH": winner.get("ws_path") or "/mqtt",
    }
    os.environ.update(updates)
    if not os.path.isfile(path):
        return
    with open(path, encoding="utf-8") as f:
        lines = f.readlines()
    keys_seen: set[str] = set()
    out: list[str] = []
    for line in lines:
        stripped = line.strip()
        if stripped and not stripped.startswith("#") and "=" in stripped:
            key = stripped.partition("=")[0].strip()
            if key in updates:
                out.append(f"{key}={updates[key]}\n")
                keys_seen.add(key)
                continue
        out.append(line)
    for key, val in updates.items():
        if key not in keys_seen:
            out.append(f"{key}={val}\n")
    with open(path, "w", encoding="utf-8") as f:
        f.writelines(out)


def probe_all(host: str, port: int, timeout_s: float = 8.0) -> dict[str, Any]:
    attempts = [
        {"name": "tcp", "tls": False, "transport": None, "ws_path": None},
        {"name": "tls", "tls": True, "transport": None, "ws_path": None},
        {"name": "wss_mqtt", "tls": True, "transport": "websockets", "ws_path": "/mqtt"},
        {"name": "wss_root", "tls": True, "transport": "websockets", "ws_path": "/"},
        {"name": "wss_ws", "tls": True, "transport": "websockets", "ws_path": "/ws"},
        {"name": "ws_mqtt_notls", "tls": False, "transport": "websockets", "ws_path": "/mqtt"},
    ]
    logs: list[str] = []
    winner: dict[str, Any] | None = None
    for a in attempts:
        ok, detail = probe_one(
            host,
            port,
            tls=a["tls"],
            transport=a["transport"],
            ws_path=a["ws_path"],
            timeout_s=timeout_s,
        )
        logs.append(("OK " if ok else "FAIL ") + detail)
        log.info("%s", logs[-1])
        if ok and winner is None:
            winner = a
            break
    return {"winner": winner, "logs": logs}
