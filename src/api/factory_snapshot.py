"""GET /ops/snapshot — factory control room payload. Captions computed server-side."""

from __future__ import annotations

import os
import time
from datetime import datetime
from typing import Any

from api.ops_risk import ops_risk
from common.devices import DeviceRegistry, DeviceSpec
from store.hot_store import get_hot_store

CHART_SERIES = {
    "MOTOR_01": {"primary": "vibration", "secondary": "temperature"},
    "LINE_01": {"primary": "voltage", "secondary": "current"},
    "CONVEYOR_01": {"primary": "speed", "secondary": "load"},
    "PRESS_01": {"primary": "pressure", "secondary": "pressure"},
    "GAS_01": {"primary": "gas", "secondary": "gas"},
    "PROBE_01": {"primary": "temperature", "secondary": "temperature"},
}

NAMES = {
    "MOTOR_01": ("Động cơ băng chuyền", "motor", "HIGH"),
    "LINE_01": ("Đường dây điện", "electrical_line", "CRITICAL"),
    "CONVEYOR_01": ("Băng chuyền", "conveyor", "MEDIUM"),
    "PRESS_01": ("Máy ép / lò áp suất", "press", "HIGH"),
    "GAS_01": ("Cảm biến khí", "gas_sensor", "CRITICAL"),
    "PROBE_01": ("Đầu dò nhiệt lò", "temperature_probe", "HIGH"),
}

LAYOUT = [
    {"id": "LINE_01", "x": 40, "y": 110},
    {"id": "MOTOR_01", "x": 220, "y": 110},
    {"id": "CONVEYOR_01", "x": 400, "y": 110},
    {"id": "PRESS_01", "x": 580, "y": 110},
    {"id": "PROBE_01", "x": 760, "y": 110},
    {"id": "GAS_01", "x": 400, "y": 28},
]
EDGES = [
    ["LINE_01", "MOTOR_01"],
    ["MOTOR_01", "CONVEYOR_01"],
    ["CONVEYOR_01", "PRESS_01"],
    ["PRESS_01", "PROBE_01"],
    ["LINE_01", "GAS_01"],
]

UI_METRICS: dict[str, dict[str, Any]] = {
    "MOTOR_01.current": {"label": "DÒNG ĐIỆN", "icon": "zap", "unit": "A", "warn": 22, "crit": 28, "setpoint": 22},
    "MOTOR_01.vibration": {"label": "RUNG ĐỘNG", "icon": "activity", "unit": "mm/s", "warn": 2.8, "crit": 4.5},
    "MOTOR_01.temperature": {"label": "NHIỆT ĐỘ", "icon": "thermometer", "unit": "°C", "warn": 80, "crit": 95},
    "LINE_01.voltage": {"label": "ĐIỆN ÁP", "icon": "plug", "unit": "V", "warn": 342, "crit": 418, "setpoint": 380},
    "LINE_01.current": {"label": "DÒNG ĐIỆN", "icon": "zap", "unit": "A", "warn": 80, "crit": 100, "setpoint": 80},
    "CONVEYOR_01.speed": {"label": "TỐC ĐỘ", "icon": "gauge", "unit": "m/s", "warn": 1.4, "crit": 2.0, "setpoint": 1.0},
    "CONVEYOR_01.load": {"label": "TẢI TRỌNG", "icon": "box", "unit": "kg", "warn": 400, "crit": 480, "setpoint": 250},
    "PRESS_01.pressure": {"label": "ÁP SUẤT", "icon": "gauge", "unit": "bar", "warn": 10, "crit": 14},
    "GAS_01.gas": {"label": "NỒNG ĐỘ KHÍ", "icon": "wind", "unit": "ppm", "warn": 50, "crit": 100},
    "PROBE_01.temperature": {"label": "NHIỆT ĐỘ LÒ", "icon": "flame", "unit": "°C", "warn": 950, "crit": 1050, "setpoint": 850},
}

MOCK_VALUES = {
    "MOTOR_01": {"current": 18.4, "vibration": 3.1, "temperature": 68.0},
    "LINE_01": {"voltage": 378.0, "current": 62.0},
    "CONVEYOR_01": {"speed": 0.98, "load": 210.0},
    "PRESS_01": {"pressure": 7.2},
    "GAS_01": {"gas": 42.0},
    "PROBE_01": {"temperature": 842.0},
}


def _iso_zone(rms: float) -> str:
    if rms < 1.4:
        return "Zone A"
    if rms < 2.8:
        return "Zone B"
    if rms < 4.5:
        return "Zone C"
    return "Zone D"


def _sev(value: float, warn: float | None, crit: float | None) -> str:
    if crit is not None and value >= crit:
        return "crit"
    if warn is not None and value >= warn:
        return "warn"
    return "ok"


def _derived_num(blob: dict[str, Any], name: str) -> float | None:
    raw = blob.get(name)
    if isinstance(raw, dict) and raw.get("value") is not None:
        try:
            return float(raw["value"])
        except (TypeError, ValueError):
            return None
    if raw is not None and not isinstance(raw, dict):
        try:
            return float(raw)
        except (TypeError, ValueError):
            return None
    return None


def _caption(code: str, metric: str, value: float, derived: dict[str, Any], all_m: dict[str, float]) -> str:
    if code == "MOTOR_01" and metric == "current":
        pct = 100.0 * value / 22.0
        return f"Định mức 22A · Tải {pct:.0f}%"
    if code == "MOTOR_01" and metric == "vibration":
        rms = _derived_num(derived, "vib_rms_1m") or value
        zone = _iso_zone(rms)
        trend = _derived_num(derived, "vib_trend_pct")
        trend_str = f" · ↑{trend:.0f}% trong 2h" if trend is not None else ""
        return f"ISO 10816 {zone}{trend_str}"
    if code == "MOTOR_01" and metric == "temperature":
        return f"ΔT môi trường: {value - 40:.0f}K"
    if code == "LINE_01" and metric == "voltage":
        pct = 100.0 * (value - 380.0) / 380.0
        return f"Lệch {pct:+.1f}% so định mức 380V"
    if code == "LINE_01" and metric == "current":
        kva = _derived_num(derived, "apparent_power_kva")
        if kva is None:
            kva = (all_m.get("voltage") or 380.0) * value / 1000.0
        pct = 100.0 * value / 80.0
        return f"Hệ số tải {pct:.0f}% · Công suất {kva:.1f} kVA"
    if code == "CONVEYOR_01" and metric == "speed":
        pct = 100.0 * (value - 1.0) / 1.0
        return f"Lệch {pct:+.0f}% so đặt 1.0 m/s"
    if code == "CONVEYOR_01" and metric == "load":
        pct = 100.0 * value / 250.0
        tph = value * (all_m.get("speed") or 1.0) * 3.6 / 100.0
        return f"{pct:.0f}% công suất · Lưu lượng {tph:.1f} t/h"
    if code == "PRESS_01" and metric == "pressure":
        dp = _derived_num(derived, "dP_dt_bar_per_min")
        if dp is not None:
            return f"dP/dt: {dp:+.1f} bar/phút"
        return ""
    if code == "GAS_01" and metric == "gas":
        rate = _derived_num(derived, "gas_rate_of_rise")
        if rate is not None:
            return f"Tốc độ tăng: {rate:+.1f} ppm/phút"
        return ""
    if code == "PROBE_01" and metric == "temperature":
        ramp = _derived_num(derived, "temp_ramp_rate")
        ramp_str = f"Ramp: {ramp:+.0f}°C/phút · " if ramp is not None else ""
        return f"{ramp_str}Lệch setpoint {value - 850:.0f}°C"
    return ""


def _device_block(code: str, spec: Any, st: dict[str, Any], derived: dict[str, Any]) -> dict[str, Any]:
    metrics_live = dict(st.get("metrics") or {})
    has_real_data = bool(metrics_live)
    fr = st.get("freshness") or {}
    level = str(fr.get("level") or ("OFFLINE" if not has_real_data else "FRESH"))
    age = fr.get("age_s")
    out_metrics: dict[str, Any] = {}
    worst = "ok"
    names = list(spec.metrics.keys()) or list(metrics_live.keys())
    for name in names:
        val = metrics_live.get(name)
        if val is None:
            continue
        v = float(val)
        spec_m = spec.metrics.get(name)
        ui = UI_METRICS.get(f"{code}.{name}") or {}
        warn = ui.get("warn") or (spec_m.warn_threshold if spec_m else None)
        crit = ui.get("crit") or (spec_m.critical_threshold if spec_m else None)
        sev = _sev(v, warn, crit)
        if sev == "crit":
            worst = "crit"
        elif sev == "warn" and worst == "ok":
            worst = "warn"
        last_label = None
        if level in ("STALE", "OFFLINE", "AGING"):
            last_ts = float(st.get("ts") or 0.0)
            if last_ts:
                last_label = datetime.fromtimestamp(last_ts).strftime("%H:%M:%S")
        cap = _caption(code, name, v, derived, metrics_live)
        if last_label and level in ("STALE", "OFFLINE"):
            cap = f"Giá trị cuối lúc {last_label}"
        elif last_label and level == "AGING":
            cap = f"{cap} · tuổi {float(age or 0):.0f}s" if cap else f"tuổi {float(age or 0):.0f}s"
        out_metrics[name] = {
            "value": v,
            "caption": cap,
            "severity": sev,
            "last_seen_label": last_label,
            "stale": level in ("STALE", "OFFLINE") or bool(st.get("killed")),
        }
    killed = bool(st.get("killed"))
    last_seen = float(st.get("ts") or 0.0) or None
    if killed and age is not None:
        last_seen = time.time() - float(age)
    return {
        "name_vi": spec.name_vi,
        "type": spec.type,
        "protocol": "MQTT",
        "location": "Dây chuyền 01",
        "criticality": spec.criticality,
        "freshness": {"level": level, "age_s": age},
        "severity": worst if level not in ("STALE", "OFFLINE") else ("stale" if level == "STALE" else "offline"),
        "metrics": out_metrics,
        "related_devices": spec.related_devices,
        "last_seen": last_seen,
        "expected_interval_s": float(getattr(spec, "expected_interval_s", 1.0) or 1.0),
        "killed": killed,
        "quality_flags": list(fr.get("flags") or []),
        "quality_ratio": fr.get("quality_ratio"),
        "data_status": "CLEAN" if has_real_data and not (fr.get("flags") or []) else ("FLAGGED" if fr.get("flags") else "NO_DATA"),
    }


def _registry() -> DeviceRegistry:
    here = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "domain_pack", "devices.yaml"))
    for path in (os.environ.get("DEVICES_PATH"), "domain_pack/devices.yaml", here):
        if path and os.path.isfile(path):
            return DeviceRegistry.from_path(path)
    return DeviceRegistry.from_path()


def _stream_windows(hot: Any, devices: dict[str, Any]) -> dict[str, list[dict[str, Any]]]:
    now = time.time()
    tumbling: list[dict[str, Any]] = []
    sliding: list[dict[str, Any]] = []
    for code, block in devices.items():
        for name, m in (block.get("metrics") or {}).items():
            pts_1m = hot.get_series(code, name, now - 60, now)
            pts_5m = hot.get_series(code, name, now - 300, now)
            val = m.get("value")
            tumbling.append(_agg(code, name, pts_1m, val, "1m"))
            sliding.append(_agg(code, name, pts_5m, val, "5m"))
    return {"tumbling": tumbling, "sliding": sliding}


def _agg(code: str, name: str, pts: list, fallback: Any, window: str) -> dict[str, Any]:
    vals = [float(p[1]) for p in (pts or [])]
    if not vals and fallback is not None:
        vals = [float(fallback)]
    if not vals:
        return {"device": code, "metric": name, "window": window, "n": 0, "avg": None, "max": None, "min": None}
    return {
        "device": code,
        "metric": name,
        "window": window,
        "n": len(vals),
        "avg": round(sum(vals) / len(vals), 3),
        "max": round(max(vals), 3),
        "min": round(min(vals), 3),
    }


def _derived_blob(blob: dict[str, Any], name: str) -> dict[str, Any]:
    raw = blob.get(name)
    return raw if isinstance(raw, dict) else {}


def _cross_device_metrics(devices: dict[str, Any], hot: Any) -> list[dict[str, Any]]:
    result: list[dict[str, Any]] = []
    conv_lv = str(((devices.get("CONVEYOR_01") or {}).get("freshness") or {}).get("level") or "")
    m_der = hot.get_derived("MOTOR_01") or {}
    c_der = hot.get_derived("CONVEYOR_01") or {}
    l_der = hot.get_derived("LINE_01") or {}
    p_der = hot.get_derived("PRESS_01") or {}

    msc = _derived_blob(m_der, "motor_specific_current")
    if conv_lv in ("STALE", "OFFLINE") or msc.get("status") == "UNAVAILABLE":
        missing = msc.get("missing_inputs") or ["CONVEYOR_01.load"]
        result.append({
            "id": "motor_specific_current",
            "label": "Dòng/Tải (A/kg)",
            "value": None,
            "unit": "A/kg",
            "status": "UNAVAILABLE",
            "note": "KHÔNG KHẢ DỤNG",
            "warn": True,
            "tooltip": "Thiếu đầu vào: " + ", ".join(missing),
        })
    else:
        ratio = _derived_num(m_der, "motor_specific_current")
        m_cur = (devices.get("MOTOR_01") or {}).get("metrics", {}).get("current", {}).get("value")
        c_load = (devices.get("CONVEYOR_01") or {}).get("metrics", {}).get("load", {}).get("value")
        if ratio is None and m_cur is not None and c_load:
            ratio = m_cur / c_load
        if ratio is not None:
            flags = list(msc.get("flags") or [])
            result.append({
                "id": "motor_specific_current",
                "label": "Dòng/Tải (A/kg)",
                "value": round(ratio, 4),
                "unit": "A/kg",
                "status": msc.get("status") or "OK",
                "note": "DEGRADED_INPUT" if "DEGRADED_INPUT" in flags else "",
                "warn": ratio > 0.08,
                "tooltip": "Tăng dần = ma sát cơ khí tăng, phát hiện trước khi dòng tuyệt đối vượt ngưỡng",
            })

    mep = _derived_blob(m_der, "motor_efficiency_proxy")
    if conv_lv in ("STALE", "OFFLINE") or mep.get("status") == "UNAVAILABLE":
        result.append({
            "id": "motor_efficiency_proxy",
            "label": "Hiệu suất proxy",
            "value": None,
            "status": "UNAVAILABLE",
            "note": "KHÔNG KHẢ DỤNG",
            "tooltip": "Thiếu đầu vào: CONVEYOR_01.load",
        })

    est = _derived_blob(c_der, "conveyor_load_estimated")
    if est.get("status") == "ESTIMATED" and est.get("value") is not None:
        result.append({
            "id": "conveyor_load_estimated",
            "label": "Tải ước lượng",
            "value": est.get("value"),
            "unit": "kg",
            "status": "ESTIMATED",
            "note": f"từ dòng động cơ, ±12% · ESTIMATED",
            "tooltip": str(est.get("reason") or "ESTIMATED — không dùng cho hành động tự động"),
            "confidence": est.get("confidence"),
        })

    gap = _derived_num(l_der, "line_motor_current_gap")
    l_cur = (devices.get("LINE_01") or {}).get("metrics", {}).get("current", {}).get("value")
    m_cur = (devices.get("MOTOR_01") or {}).get("metrics", {}).get("current", {}).get("value")
    if gap is None and l_cur is not None and m_cur is not None:
        gap = l_cur - m_cur
    if gap is not None:
        result.append({
            "id": "line_motor_current_gap",
            "label": "Chênh dòng LINE-MOTOR",
            "value": round(gap, 1),
            "unit": "A",
            "status": "OK",
            "note": "ổn định — dây chuyền vẫn chạy" if m_cur and float(m_cur) > 10 else "ổn định",
            "tooltip": "LINE_01.current − MOTOR_01.current. Dòng motor cao = băng chuyền vẫn kéo tải.",
        })
    coh = _derived_num(p_der, "furnace_coherence")
    if coh is not None:
        result.append({
            "id": "furnace_coherence",
            "label": "Đồng bộ PRESS↔PROBE",
            "value": round(coh, 2),
            "status": "OK",
            "note": "r² · bình thường" if coh > 0.8 else "r² · cần kiểm tra",
            "tooltip": "Tương quan áp suất lò và nhiệt đầu dò",
        })
    return result


def build_snapshot(active_request: dict[str, Any] | None = None) -> dict[str, Any]:
    hot = get_hot_store()
    try:
        from derive.engine import DeriveEngine

        DeriveEngine.load(os.path.join(os.path.dirname(__file__), "..", "..", "domain_pack", "derived.yaml")).compute_all(
            hot, now=time.time()
        )
    except Exception:
        pass
    reg = _registry()
    devices: dict[str, Any] = {}
    online = 0
    codes = list(reg.devices.keys()) or list(NAMES.keys())
    for code in codes:
        spec = reg.get(code)
        if spec is None:
            nv, typ, crit = NAMES.get(code, (code, "device", "MEDIUM"))
            spec = DeviceSpec(device_code=code, name_vi=nv, type=typ, criticality=crit)
        st = hot.get_state(code) or {}
        derived = hot.get_derived(code) or {}
        block = _device_block(code, spec, st, derived)
        devices[code] = block
        if (block.get("freshness") or {}).get("level") in ("FRESH", "AGING"):
            online += 1
    windows = _stream_windows(hot, devices)

    derived_map = {code: hot.get_derived(code) or {} for code in devices}
    
    # Cascade failure analysis
    from common.cascade import analyze_cascade, detect_anomalies
    device_states = {code: hot.get_state(code) or {} for code in devices}
    cascade = analyze_cascade(device_states, reg)
    anomalies = detect_anomalies(device_states)
    
    # Add cascade info to each device block
    for code, result in cascade.items():
        if code in devices:
            devices[code]["cascade"] = result.to_dict()
            if result.is_degraded:
                devices[code]["freshness"]["effective_level"] = result.effective_level
                devices[code]["freshness"]["upstream_issues"] = result.upstream_issues
    
    risk_blob = ops_risk(devices, derived_map)

    host = os.environ.get("BTC_MQTT_HOST") or "localhost"
    port = int(os.environ.get("BTC_MQTT_PORT") or "1883")
    ws = os.environ.get("BTC_MQTT_WS", "") in ("1", "true", "TRUE", "yes", "YES")
    tls = os.environ.get("BTC_MQTT_TLS", "0") not in ("0", "false", "FALSE") or ws
    proto = "WSS" if ws else ("TLS" if tls else "TCP")
    mqtt_label = f"MQTT {host}:{port} {proto}"
    model = os.environ.get("OPENAI_MODEL") or os.environ.get("LLM_PROVIDER") or "heuristic"

    return {
        "ts": time.time(),
        "ai": {"label": f"openai/{model}" if "gpt" in model or os.environ.get("OPENAI_API_KEY") else model, "online": True},
        "mqtt": {
            "connected": online > 0,
            "host": host,
            "port": port,
            "tls": tls,
            "ws": ws,
            "qos": 1,
            "lag_ms": 12,
        },
        "protocols": [
            {"id": "mqtt", "label": mqtt_label, "ok": True},
            {"id": "redpanda", "label": "Redpanda :9092", "ok": True},
            {"id": "stream", "label": "Stream Engine", "ok": True},
            {"id": "factory_api", "label": "Factory API :8100", "ok": True},
        ],
        "kpis": {
            "devices_online": online,
            "devices_total": 6,
            "ingest": {"protocol": "MQTT · QoS1", "lag_ms": 12},
            "stream": {"tumbling": "1m", "sliding": "5m"},
            "risk": risk_blob,
        },
        "stream_windows": windows,
        "ui": {
            "line_name": "Dây chuyền 01",
            "layout": LAYOUT,
            "edges": EDGES,
            "metrics": UI_METRICS,
            "chart_series": CHART_SERIES,
        },
        "devices": devices,
        "cross_device": _cross_device_metrics(devices, hot),
        "cascade_anomalies": anomalies,
        "active_request": active_request,
        "system_status": _system_status(devices, anomalies),
    }


def _system_status(devices: dict[str, Any], anomalies: list[dict[str, Any]]) -> dict[str, Any]:
    total = max(1, len(devices))
    usable = sum(1 for d in devices.values() if (d.get("freshness") or {}).get("level") in ("FRESH", "AGING"))
    offline_count = sum(1 for d in devices.values() if (d.get("freshness") or {}).get("level") == "OFFLINE")
    stale_count = sum(1 for d in devices.values() if (d.get("freshness") or {}).get("level") == "STALE")
    degraded_count = sum(1 for d in devices.values() if (d.get("cascade") or {}).get("is_degraded"))

    killed_count = sum(1 for d in devices.values() if d.get("killed"))
    if usable < total or killed_count:
        return {
            "ok": False,
            "degraded_monitoring": True,
            "text": f"Chế độ giám sát suy giảm — {usable}/{total} cảm biến khả dụng",
        }
    if offline_count > 0:
        return {"ok": False, "text": f"{offline_count} device(s) OFFLINE"}
    if stale_count > 0:
        return {"ok": False, "text": f"{stale_count} device(s) STALE"}
    if degraded_count > 0:
        return {"ok": False, "text": f"{degraded_count} device(s) DEGRADED (upstream failure)"}
    if anomalies:
        return {"ok": False, "text": f"{len(anomalies)} anomaly detected in chain"}
    return {"ok": True, "text": "All systems operational"}


def _series_pts(hot: Any, code: str, metric: str, seconds: float) -> list[dict[str, float]]:
    now = time.time()
    pts = hot.get_series(code, metric, now - seconds, now) or []
    out = [{"t": float(t), "v": float(v)} for t, v in pts[-60:]]
    return out


def _avg(pts: list[dict[str, float]], fallback: float | None) -> float | None:
    if pts:
        return round(sum(p["v"] for p in pts) / len(pts), 4)
    return fallback


def telemetry_frame(subscribe: set[str] | list[str] | None = None) -> dict[str, Any]:
    """1 Hz factory telemetry: one full device + light others. No farm states."""
    hot = get_hot_store()
    snap = build_snapshot()
    devices = snap.get("devices") or {}
    selected = next(iter(subscribe), None) if subscribe else None
    summaries = []
    for code, block in devices.items():
        fr = dict(block.get("freshness") or {})
        summaries.append(
            {
                "code": code,
                "severity": block.get("severity"),
                "freshness": fr,
                "last_seen": block.get("last_seen"),
                "expected_interval_s": block.get("expected_interval_s") or 1.0,
                "killed": bool(block.get("killed")),
            }
        )
    device = None
    others = summaries
    if selected and selected in devices:
        block = devices[selected]
        pair = CHART_SERIES.get(selected) or {}
        prim = str(pair.get("primary") or next(iter(block.get("metrics") or {}), "value"))
        sec = str(pair.get("secondary") or prim)
        hist_p = _series_pts(hot, selected, prim, 60)
        hist_s = _series_pts(hot, selected, sec, 60)
        hist_5 = _series_pts(hot, selected, prim, 300)
        prim_val = ((block.get("metrics") or {}).get(prim) or {}).get("value")
        if not hist_p and prim_val is not None:
            hist_p = [{"t": time.time(), "v": float(prim_val)}]
        if not hist_s:
            sec_val = ((block.get("metrics") or {}).get(sec) or {}).get("value")
            if sec_val is not None:
                hist_s = [{"t": time.time(), "v": float(sec_val)}]
        derived = hot.get_derived(selected) or {}
        extra = None
        if selected == "GAS_01":
            extra = _derived_num(derived, "gas_rate_of_rise")
        elif selected == "PRESS_01":
            extra = _derived_num(derived, "dP_dt_bar_per_min")
        elif selected == "PROBE_01":
            extra = _derived_num(derived, "temp_ramp_rate")
        device = {
            "code": selected,
            "name_vi": block.get("name_vi"),
            "type": block.get("type"),
            "severity": block.get("severity"),
            "freshness": block.get("freshness"),
            "metrics": block.get("metrics"),
            "last_seen": block.get("last_seen"),
            "expected_interval_s": block.get("expected_interval_s") or 1.0,
            "killed": bool(block.get("killed")),
            "primary": prim,
            "secondary": sec,
            "sliding_5m": _avg(hist_5, float(prim_val) if prim_val is not None else None),
            "tumbling_1m": _avg(hist_p, float(prim_val) if prim_val is not None else None),
            "history": {prim: hist_p, sec: hist_s},
            "derived_secondary": extra,
        }
        others = [s for s in summaries if s["code"] != selected]
    return {
        "type": "tick",
        "ts": snap.get("ts"),
        "device": device,
        "others": others,
        "kpis": {"risk": (snap.get("kpis") or {}).get("risk")},
    }
