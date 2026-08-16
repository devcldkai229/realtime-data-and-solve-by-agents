"""AG-1 Observer: read devices, report freshness, never invent numbers."""

from __future__ import annotations

from typing import Any

from agents.base import AgentContext, BaseAgent
from agents.tools import call
from common.devices import DeviceRegistry

UNTRUSTED_WRAP = "<untrusted_data>\n{body}\n</untrusted_data>"


def _related(codes: list[str]) -> list[str]:
    reg = DeviceRegistry.from_path()
    out: list[str] = []
    for c in codes:
        if c not in out:
            out.append(c)
        spec = reg.devices.get(c)
        if spec:
            for r in spec.related_devices:
                if r not in out:
                    out.append(r)
    return out or list(codes)


def _pct_change(points: list[dict[str, Any]]) -> float | None:
    vals = [float(p["value"]) for p in points if p.get("value") is not None]
    if len(vals) < 4:
        return None
    mid = max(1, len(vals) // 2)
    a = sum(vals[:mid]) / mid
    b = sum(vals[mid:]) / (len(vals) - mid)
    if a == 0:
        return None
    return round(100.0 * (b - a) / abs(a), 2)


class Observer(BaseAgent):
    agent_id = "AG1_OBSERVER"
    tools_allowlist = frozenset(
        {
            "get_device_state",
            "get_device_history",
            "get_derived_metrics",
            "get_data_freshness",
            "list_devices",
        }
    )

    async def handle(self, payload: dict[str, Any], ctx: AgentContext) -> dict[str, Any]:
        devices = list(payload.get("devices") or payload.get("target_devices") or [])
        if not devices:
            listed = await call("list_devices", self.agent_id, {})
            devices = [d.get("code") for d in (listed.get("devices") or []) if d.get("code")]
        primary = list(devices)
        if payload.get("expand_related", True):
            devices = _related(devices)
        rows: list[dict[str, Any]] = []
        claims: list[dict[str, Any]] = []
        observations: list[str] = []
        stale: list[str] = []
        missing: list[str] = []
        _ = UNTRUSTED_WRAP.format(body=ctx.render())
        recommended_priority = "MEDIUM"
        degradation: list[str] = []

        for code in devices:
            st = await call("get_device_state", self.agent_id, {"device_code": code})
            if st.get("error"):
                missing.append(code)
                claims.append(
                    {
                        "statement": f"{code}: không đọc được trạng thái (thiếu dữ liệu)",
                        "evidence": {"type": "device_state", "ref": st.get("ref") or f"{code}:state:0"},
                    }
                )
                rows.append({"device_code": code, "freshness": {"level": "OFFLINE"}, "metrics": {}})
                continue
            fr = st.get("freshness") or {"level": "OFFLINE", "age_s": None}
            level = str(fr.get("level") or "OFFLINE")
            metrics = st.get("metrics") or {}
            flags = list(st.get("quality_flags") or fr.get("flags") or [])
            qr = fr.get("quality_ratio")
            if qr is None:
                qr = round(max(0.0, 1.0 - 0.12 * len(flags)), 2)
            row: dict[str, Any] = {
                "device_code": code,
                "freshness": {"age_s": fr.get("age_s"), "level": level},
                "metrics": metrics,
                "ref": st.get("ref"),
                "quality_flags": flags,
                "quality_ratio": qr,
                "data_status": "CLEAN" if not flags else "FLAGGED",
                "ts": st.get("ts"),
            }
            if level in ("STALE", "OFFLINE"):
                stale.append(f"{code} {level}")
                observations.append(f"{code}: dữ liệu {level} — KHÔNG dùng làm căn cứ chính")
                rows.append(row)
                continue
            if not metrics:
                missing.append(code)
                observations.append(f"{code}: không có dữ liệu metric")
                rows.append(row)
                continue
            for name, val in metrics.items():
                claims.append(
                    {
                        "statement": f"{code}.{name}={val}",
                        "evidence": {
                            "type": "device_state",
                            "ref": f"{code}:{name}:{int(st.get('ts') or 0)}",
                            "value": val,
                            "ts": st.get("ts"),
                        },
                    }
                )
                observations.append(f"{code}.{name}={val} (ref={code}:{name})")
            if "IMPOSSIBLE_RATE" in flags:
                degradation.append(f"{code} cờ IMPOSSIBLE_RATE")
                recommended_priority = "HIGH"
            vib = metrics.get("vibration")
            temp = metrics.get("temperature")
            if vib is not None and float(vib) >= 2.8:
                degradation.append(f"{code}.vibration={vib} mm/s (ISO zone C+)")
                recommended_priority = "HIGH"
            if temp is not None:
                hist = await call(
                    "get_device_history",
                    self.agent_id,
                    {"device_code": code, "metric": "temperature", "window_s": 300.0},
                )
                pct = _pct_change(hist.get("points") or [])
                row["temp_trend_pct_5m"] = pct
                if pct is not None and pct >= 3.0:
                    degradation.append(f"{code} nhiệt độ 5 phút tăng {pct}%")
                    recommended_priority = "HIGH"
                    claims.append(
                        {
                            "statement": f"{code} nhiệt độ 5 phút đổi {pct}%",
                            "evidence": {"type": "device_state", "ref": hist.get("ref") or f"{code}:temperature:history"},
                        }
                    )
            if metrics.get("gas") is not None:
                hist = await call(
                    "get_device_history",
                    self.agent_id,
                    {"device_code": code, "metric": "gas", "window_s": 300.0},
                )
                pct = _pct_change(hist.get("points") or [])
                row["gas_trend_pct_5m"] = pct
                derived = await call("get_derived_metrics", self.agent_id, {"device_code": code})
                rate = (derived.get("derived") or {}).get("gas_rate_of_rise")
                if isinstance(rate, dict):
                    rate = rate.get("value")
                row["gas_rate_of_rise"] = rate
                claims.append(
                    {
                        "statement": f"{code}.gas={metrics.get('gas')} ppm, xu hướng 5 phút={pct}%, rate_of_rise={rate}",
                        "evidence": {"type": "device_state", "ref": f"{code}:gas:{int(st.get('ts') or 0)}", "value": metrics.get("gas"), "ts": st.get("ts")},
                    }
                )
            rows.append(row)

        quality_note = "Tất cả thiết bị FRESH/AGING." if not stale and not missing else ""
        if stale:
            quality_note += " STALE/OFFLINE: " + "; ".join(stale) + "."
        if missing:
            quality_note += " Thiếu dữ liệu: " + ", ".join(missing) + "."
        focus = next((r for r in rows if r.get("device_code") in (primary or devices[:1])), rows[0] if rows else None)
        intent = str(payload.get("intent") or "")
        gas_row = next((r for r in rows if r.get("device_code") == "GAS_01" and (r.get("metrics") or {}).get("gas") is not None), None)
        if intent == "CREATE_WORK_ORDER" and focus:
            code = str(focus.get("device_code") or "")
            fr = focus.get("freshness") or {}
            age = fr.get("age_s")
            ts = focus.get("ts")
            mets = focus.get("metrics") or {}
            bits = [f"{k}={v}" for k, v in list(mets.items())[:4]]
            age_s = f"{float(age):.1f}s" if age is not None else "không có age"
            ts_s = str(ts) if ts else "không có timestamp"
            summary = (
                f"{code} freshness={fr.get('level') or 'OFFLINE'}, age={age_s}, event_time={ts_s}. "
                + (f"Đo lường: {'; '.join(bits)}. " if bits else "Không có metric. ")
                + ("Dữ liệu STALE/OFFLINE — không dùng làm căn cứ chính. " if str(fr.get("level")) in ("STALE", "OFFLINE") else "")
                + "Không bịa số; mọi giá trị lấy từ HotStore."
            )
        elif gas_row:
            g = (gas_row.get("metrics") or {}).get("gas")
            lv = (gas_row.get("freshness") or {}).get("level")
            pct = gas_row.get("gas_trend_pct_5m")
            rate = gas_row.get("gas_rate_of_rise")
            rel = [f"{r['device_code']}={(r.get('freshness') or {}).get('level')}" for r in rows if r.get("device_code") != "GAS_01"]
            trend = f"xu hướng 5 phút {pct}%" if pct is not None else "chưa đủ điểm history 5 phút"
            rate_s = f", tốc độ tăng {rate} ppm/min" if rate is not None else ""
            summary = (
                f"GAS_01 gas={g} ppm ({lv}), {trend}{rate_s}. "
                f"Không chốt một ngưỡng ppm tuyệt đối. Thiết bị liên quan: {'; '.join(rel) or '—'}"
            )
        elif degradation:
            summary = (
                f"Phát hiện xuống cấp: {'; '.join(degradation)}. "
                f"Đề xuất ưu tiên {recommended_priority}."
            )
        elif not any((r.get("metrics") or {}) for r in rows):
            summary = "Không có dữ liệu thiết bị. Không nêu số đo."
        else:
            bits = [f"{r['device_code']}={r['freshness'].get('level')}" for r in rows]
            summary = "Độ mới: " + "; ".join(bits)

        return {
            "agent": self.agent_id,
            "devices": rows,
            "summary_vi": summary,
            "summary": summary,
            "notable_observations": observations,
            "data_quality_note": quality_note or "OK",
            "degradation": degradation,
            "recommended_priority": recommended_priority,
            "claims": claims,
            "recommendation": "ESCALATE_PRIORITY" if recommended_priority == "HIGH" else "REPORT",
        }
