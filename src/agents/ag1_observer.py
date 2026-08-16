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
        devices = _related(devices)
        rows: list[dict[str, Any]] = []
        claims: list[dict[str, Any]] = []
        observations: list[str] = []
        stale: list[str] = []
        missing: list[str] = []
        _ = UNTRUSTED_WRAP.format(body=ctx.render())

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
            row = {
                "device_code": code,
                "freshness": {"age_s": fr.get("age_s"), "level": level},
                "metrics": metrics,
                "ref": st.get("ref"),
                "quality_flags": st.get("quality_flags") or [],
            }
            rows.append(row)
            claims.append(
                {
                    "statement": f"{code} freshness={level} age_s={fr.get('age_s')}",
                    "evidence": {"type": "device_state", "ref": st.get("ref") or f"{code}:state:0"},
                }
            )
            if level in ("STALE", "OFFLINE"):
                stale.append(f"{code} {level}")
                observations.append(f"{code}: dữ liệu {level} — KHÔNG dùng làm căn cứ chính")
                continue
            if not metrics:
                missing.append(code)
                observations.append(f"{code}: không có dữ liệu metric")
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

        quality_note = "Tất cả thiết bị FRESH/AGING." if not stale and not missing else ""
        if stale:
            quality_note += " STALE/OFFLINE: " + "; ".join(stale) + "."
        if missing:
            quality_note += " Thiếu dữ liệu: " + ", ".join(missing) + "."
        if not any((r.get("metrics") or {}) for r in rows):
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
            "claims": claims,
            "recommendation": "REPORT",
        }
