"""Operational risk score 0–100 with named contributors."""

from __future__ import annotations

from typing import Any

LEVELS = ("NORMAL", "WATCH", "WARNING", "CRITICAL")


def _level(score: int) -> str:
    if score >= 80:
        return "CRITICAL"
    if score >= 55:
        return "WARNING"
    if score >= 30:
        return "WATCH"
    return "NORMAL"


def ops_risk(devices: dict[str, Any], derived: dict[str, dict[str, Any]] | None = None) -> dict[str, Any]:
    """devices: snapshot device blocks. derived: optional per-code derived maps."""
    derived = derived or {}
    contributors: list[dict[str, Any]] = []
    score = 0

    def add(device: str, reason: str, points: int) -> None:
        nonlocal score
        if points <= 0:
            return
        score += points
        contributors.append({"device": device, "reason": reason, "points": points})

    for code, block in (devices or {}).items():
        fr = block.get("freshness") or {}
        level = fr.get("level") or ""
        effective = fr.get("effective_level") or level
        upstream_issues = fr.get("upstream_issues") or []
        
        if level == "OFFLINE":
            add(code, "OFFLINE — không dùng cho quyết định tự động", 22)
        elif level == "STALE":
            add(code, "STALE — dữ liệu cũ", 14)
        elif level == "AGING":
            add(code, "AGING", 4)
        
        # Cascade failures: upstream device is down
        if upstream_issues:
            if any("OFFLINE" in issue for issue in upstream_issues):
                add(code, f"DEGRADED: upstream offline ({', '.join(upstream_issues)})", 18)
            else:
                add(code, f"DEGRADED: upstream stale ({', '.join(upstream_issues)})", 10)

        for name, m in (block.get("metrics") or {}).items():
            sev = (m or {}).get("severity")
            if sev == "crit":
                add(code, f"{name} vượt ngưỡng critical", 18)
            elif sev == "warn":
                add(code, f"{name} vượt ngưỡng warn", 8)

    vib = ((devices.get("MOTOR_01") or {}).get("metrics") or {}).get("vibration") or {}
    v = vib.get("value")
    if v is not None:
        if float(v) >= 4.5:
            add("MOTOR_01", "ISO 10816 Zone D", 16)
        elif float(v) >= 2.8:
            add("MOTOR_01", "ISO 10816 Zone C", 8)

    gas_d = derived.get("GAS_01") or {}
    rate = None
    raw = gas_d.get("gas_rate_of_rise")
    if isinstance(raw, dict) and raw.get("value") is not None:
        rate = float(raw["value"])
    elif raw is not None and not isinstance(raw, dict):
        try:
            rate = float(raw)
        except (TypeError, ValueError):
            rate = None
    if rate is not None and rate >= 10:
        add("GAS_01", f"gas_rate_of_rise {rate:.1f} ppm/phút", 20)
    elif rate is not None and rate >= 5:
        add("GAS_01", f"gas_rate_of_rise {rate:.1f} ppm/phút", 10)

    score = max(0, min(100, score))
    return {"score": score, "level": _level(score), "contributors": contributors}
