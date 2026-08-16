"""AG-3 Safety: gas rate of rise, ISO vibration, freshness-aware risk."""

from __future__ import annotations

from typing import Any

from agents.base import AgentContext, BaseAgent
from agents.tools import call
from common.format_vi import fmt_ppm, fmt_ppm_per_min


def _derived_value(blob: dict[str, Any], name: str) -> Any:
    raw = (blob.get("derived") or {}).get(name)
    if isinstance(raw, dict):
        return raw.get("value")
    return raw


class Safety(BaseAgent):
    agent_id = "AG3_SAFETY"
    tools_allowlist = frozenset(
        {
            "get_device_state",
            "get_derived_metrics",
            "get_data_freshness",
            "get_safety_rules",
        }
    )

    async def handle(self, payload: dict[str, Any], ctx: AgentContext) -> dict[str, Any]:
        devices = list(payload.get("devices") or payload.get("target_devices") or ["GAS_01"])
        intent = str(payload.get("intent") or "")
        if intent != "SENSOR_LOSS" and "GAS_01" not in devices:
            devices = ["GAS_01", *devices]
        risks: list[dict[str, Any]] = []
        claims: list[dict[str, Any]] = []
        precautions: list[str] = []
        risk_level = "LOW"
        rec_action = "MONITOR"
        urgency = "LOW"
        gas_ppm = None
        gas_rate = None
        gas_fresh = None

        for code in devices:
            fr = await call("get_data_freshness", self.agent_id, {"device_code": code})
            st = await call("get_device_state", self.agent_id, {"device_code": code})
            derived = await call("get_derived_metrics", self.agent_id, {"device_code": code})
            rules = await call("get_safety_rules", self.agent_id, {"device_code": code})
            level = str((fr.get("freshness") or {}).get("level") or "OFFLINE")
            claims.append(
                {
                    "statement": f"{code} freshness={level}",
                    "evidence": {"type": "freshness", "ref": fr.get("ref") or f"{code}:freshness:0"},
                }
            )
            if level in ("STALE", "OFFLINE"):
                risks.append(
                    {
                        "type": "DATA",
                        "description": f"{code} dữ liệu {level} — không quyết định tự động",
                        "evidence_ref": fr.get("ref"),
                    }
                )
                if intent == "SENSOR_LOSS" and code.startswith("CONVEYOR"):
                    motor = await call("get_device_state", self.agent_id, {"device_code": "MOTOR_01"})
                    amps = (motor.get("metrics") or {}).get("current")
                    risks.append(
                        {
                            "type": "INDIRECT",
                            "description": (
                                f"Rủi ro trực tiếp mất CONVEYOR_01 thấp. Rủi ro gián tiếp: mất phát hiện sớm ma sát MOTOR_01. "
                                f"MOTOR_01.current={amps}A — nếu ≥10A thì băng chuyền vẫn kéo tải, hỏng cảm biến chứ không phải dừng thiết bị."
                            ),
                            "evidence_ref": motor.get("ref"),
                        }
                    )
                    if risk_level == "LOW":
                        risk_level = "MEDIUM"
                    rec_action = "REQUIRE_HUMAN"
                    claims.append(
                        {
                            "statement": f"MOTOR_01.current={amps} (cảm biến còn FRESH) — không kết luận băng chuyền dừng",
                            "evidence": {"type": "device_state", "ref": motor.get("ref") or "MOTOR_01:state:0", "value": amps},
                        }
                    )
                    continue
                risk_level = "HIGH" if risk_level != "CRITICAL" else risk_level
                rec_action = "REQUIRE_HUMAN"
                continue

            if code == "GAS_01":
                rate = _derived_value(derived, "gas_rate_of_rise")
                gas = (st.get("metrics") or {}).get("gas")
                gas_ppm = gas
                gas_rate = rate
                gas_fresh = level
                dref = derived.get("ref") or "derived:GAS_01"
                ts = int(st.get("ts") or 0)
                rate_ref = f"GAS_01:gas_rate_of_rise:{ts}"
                if rate is None:
                    claims.append(
                        {
                            "statement": "Thiếu gas_rate_of_rise — không đủ dữ liệu tốc độ tăng khí",
                            "evidence": {"type": "derived", "ref": dref},
                        }
                    )
                    risks.append(
                        {
                            "type": "GAS",
                            "description": "Không có gas_rate_of_rise; không chỉ nhìn ppm tuyệt đối",
                            "evidence_ref": dref,
                        }
                    )
                    rec_action = "VENTILATE_OR_STOP"
                    risk_level = "HIGH"
                else:
                    claims.append(
                        {
                            "statement": f"Tốc độ tăng khí {fmt_ppm_per_min(rate)}",
                            "evidence": {
                                "type": "derived",
                                "ref": rate_ref,
                                "value": rate,
                            },
                        }
                    )
                    precautions.append("Dùng rate of rise, không chỉ ppm tuyệt đối")
                    try:
                        rv = float(rate)
                    except (TypeError, ValueError):
                        rv = 0.0
                    if rv >= 10:
                        risk_level = "CRITICAL"
                        rec_action = "STOP_PRODUCTION_LINE"
                        urgency = "IMMEDIATE"
                    elif rv >= 5:
                        risk_level = "HIGH"
                        rec_action = "VENTILATE_AREA"
                        urgency = "HIGH"
                    elif rv >= 2:
                        risk_level = "MEDIUM"
                        rec_action = "VENTILATE_AREA"
                        urgency = "MEDIUM"
                    risks.append(
                        {
                            "type": "GAS",
                            "description": f"Tốc độ tăng khí {fmt_ppm_per_min(rate)} (không dùng mỗi ppm tuyệt đối {fmt_ppm(gas)})",
                            "evidence_ref": rate_ref,
                        }
                    )

            if code == "MOTOR_01":
                vib = _derived_value(derived, "vib_rms_1m")
                if vib is None:
                    vib = (st.get("metrics") or {}).get("vibration")
                dref = derived.get("ref") or st.get("ref")
                if vib is not None:
                    claims.append(
                        {
                            "statement": f"vib_rms_1m hoặc vibration={vib} (ISO 10816)",
                            "evidence": {"type": "derived", "ref": dref or "derived:MOTOR_01", "value": vib},
                        }
                    )
                    try:
                        vv = float(vib)
                    except (TypeError, ValueError):
                        vv = 0.0
                    if vv >= 4.5:
                        risk_level = "CRITICAL"
                        rec_action = "STOP_PRODUCTION_LINE"
                        risks.append({"type": "MECH", "description": "ISO zone D", "evidence_ref": dref})
                    elif vv >= 2.8:
                        if risk_level in ("LOW",):
                            risk_level = "MEDIUM"
                        risks.append({"type": "MECH", "description": "ISO zone C", "evidence_ref": dref})

            claims.append(
                {
                    "statement": f"Quy tắc an toàn {code}",
                    "evidence": {"type": "safety_rules", "ref": rules.get("ref") or f"safety:{code}"},
                }
            )

        if rec_action in ("VENTILATE_AREA", "VENTILATE_OR_STOP", "STOP_PRODUCTION_LINE"):
            precautions.extend(["Thông gió khu vực lò", "Cấm lửa", "PPE khí"])

        ai_note = ""
        try:
            llm_out = self.llm(
                f"Đánh giá an toàn nhà máy. risks={risks} rec={rec_action} level={risk_level}. "
                "Không bịa số, không chốt một ngưỡng ppm tuyệt đối. Trả lời ngắn tiếng Việt."
            )
            ai_note = str(llm_out.get("text") or "")[:800]
        except Exception:
            ai_note = ""
        if intent == "SENSOR_LOSS":
            summary = (
                f"An toàn {risk_level}. Mất giác quan CONVEYOR_01: rủi ro trực tiếp thấp; "
                "rủi ro gián tiếp là mất khả năng phát hiện sớm ma sát cơ khí MOTOR_01. "
                "Không tự dừng dây chuyền."
            )
        else:
            summary = (
            f"An toàn {risk_level}, khuyến nghị {rec_action}. "
            f"GAS_01 freshness={gas_fresh}, nồng độ hiện tại {fmt_ppm(gas_ppm)} (ngữ cảnh, không phải ngưỡng quyết định). "
            f"Tốc độ tăng khí {fmt_ppm_per_min(gas_rate)}. "
            f"Không tự dừng máy — cần quản lý ca chọn thông gió hoặc dừng khu vực."
        )
        return {
            "agent": self.agent_id,
            "risk_level": risk_level,
            "risks": risks,
            "required_precautions": precautions,
            "recommendation": {
                "action": rec_action,
                "urgency": urgency,
                "rationale": "Đánh giá khí theo gas_rate_of_rise, không chốt một mốc ppm tuyệt đối; tôn trọng freshness",
            },
            "summary": summary,
            "summary_vi": summary,
            "ai_note": ai_note,
            "claims": claims,
            "gas_ppm": gas_ppm,
            "gas_rate_of_rise": gas_rate,
        }
