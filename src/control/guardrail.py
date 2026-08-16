"""Track C guardrail rules. First VETO or REQUIRE_HUMAN wins. R7/R9/R10 skipped for whitelist."""

from __future__ import annotations

import logging
import os
import re
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

import yaml

from common.metrics import seal_guardrail_verdicts_total
from common.quality import BLOCKING_FLAGS
from store.hot_store import get_hot_store

log = logging.getLogger("control.guardrail")
ROOT = Path(__file__).resolve().parents[2]
PATH = ROOT / "domain_pack" / "guardrails.yaml"

Verdict = Literal["ALLOW", "REQUIRE_HUMAN", "VETO"]

WHITELIST_NO_FRESH_DATA = frozenset(
    {
        "CREATE_INCIDENT",
        "SEND_NOTIFICATION",
        "REQUEST_APPROVAL",
    }
)
SENSOR_TASK_TYPES = frozenset({"SENSOR_CHECK", "SENSOR_INSPECTION", "SENSOR_LOSS"})

_CMP = re.compile(r"^([\w.]+)\s*(<=|>=|<|>|==)\s*(.+)$")
_IN = re.compile(r"^([\w.]+)\s+in\s+\[(.+)\]$")
_RATE: dict[tuple[str, str], list[float]] = {}
_RUNNING: dict[str, set[str]] = {}
_PACK: dict[str, Any] | None = None


@dataclass
class GuardrailVerdict:
    rule: str
    verdict: Verdict
    explanation: str

    def as_dict(self) -> dict[str, Any]:
        return {"rule": self.rule, "verdict": self.verdict, "explanation": self.explanation}


def reset_state() -> None:
    _RATE.clear()
    _RUNNING.clear()
    global _PACK
    _PACK = None


def load_pack() -> dict[str, Any]:
    global _PACK
    if _PACK is None:
        with open(PATH, encoding="utf-8") as f:
            _PACK = yaml.safe_load(f) or {}
    return _PACK


def action_registry() -> set[str]:
    pack = load_pack()
    return {str(x) for x in (pack.get("actions") or [])}


def mark_running(device: str, action_id: str) -> None:
    _RUNNING.setdefault(device, set()).add(action_id)


def clear_running(device: str, action_id: str | None = None) -> None:
    if action_id is None:
        _RUNNING.pop(device, None)
        return
    _RUNNING.get(device, set()).discard(action_id)


def _v(verdict: Verdict, rule: str, explanation: str) -> GuardrailVerdict:
    seal_guardrail_verdicts_total.labels(verdict=verdict, rule=rule).inc()
    return GuardrailVerdict(rule=rule, verdict=verdict, explanation=explanation)


def _lookup(path: str, ctx: dict[str, Any]) -> Any:
    if path in ctx:
        return ctx[path]
    cur: Any = ctx
    for part in path.split("."):
        if isinstance(cur, dict) and part in cur:
            cur = cur[part]
        else:
            return None
    return cur


def _parse_rhs(raw: str) -> Any:
    raw = raw.strip().strip("'\"")
    try:
        return float(raw)
    except ValueError:
        return raw


def expr_holds(expr: str, ctx: dict[str, Any]) -> bool:
    expr = expr.strip()
    m_in = _IN.match(expr)
    if m_in:
        val = _lookup(m_in.group(1), ctx)
        allowed = [x.strip().strip("'\"") for x in m_in.group(2).split(",") if x.strip()]
        return str(val) in allowed
    m = _CMP.match(expr)
    if not m:
        return True
    left, op, rhs_raw = m.group(1), m.group(2), m.group(3)
    left_v = _lookup(left, ctx)
    if left_v is None:
        return False
    rhs = _parse_rhs(rhs_raw)
    try:
        lv = float(left_v)
        rv = float(rhs)
    except (TypeError, ValueError):
        lv, rv = str(left_v), str(rhs)
        if op == "==":
            return lv == rv
        return False
    if op == "<":
        return lv < rv
    if op == "<=":
        return lv <= rv
    if op == ">":
        return lv > rv
    if op == ">=":
        return lv >= rv
    return lv == rv


def device_context(codes: list[str] | None = None) -> dict[str, Any]:
    store = get_hot_store()
    ctx: dict[str, Any] = {}
    for code in codes or []:
        st = store.get_state(code) or {}
        metrics = dict(st.get("metrics") or {})
        fr = st.get("freshness") or {}
        flags = list(fr.get("flags") or st.get("quality_flags") or [])
        derived = store.get_derived(code) or {}
        nested: dict[str, Any] = {**metrics, "freshness": fr.get("level"), "flags": flags}
        for k, v in derived.items():
            val = v.get("value") if isinstance(v, dict) else v
            nested[k] = val
            ctx[k] = val
        ctx[code] = nested
        ctx[f"{code}.freshness"] = fr.get("level")
        ctx[f"{code}.flags"] = flags
    return ctx


def _kill_switch() -> bool:
    try:
        from common.config import settings

        return bool(settings.GLOBAL_AUTOMATION_DISABLED)
    except Exception:
        return os.environ.get("GLOBAL_AUTOMATION_DISABLED", "") in ("1", "true", "TRUE")


def check_all(action: dict[str, Any], context: dict[str, Any] | None = None) -> GuardrailVerdict:
    """Run R1–R9. First non-ALLOW wins."""
    action_id = str(action.get("action_id") or action.get("type") or action.get("action") or "")
    device = str(action.get("device_code") or action.get("device") or "")
    confidence = float(action.get("confidence", 1.0))
    ctx = dict(context or {})
    devices = list(action.get("devices") or ([device] if device else []))
    if devices:
        merged = device_context(devices)
        merged.update(ctx)
        ctx = merged

    registry = action_registry()
    if action_id not in registry:
        return _v("VETO", "R1_ALLOWLIST", f"{action_id} not in action registry")

    pack = load_pack()
    physics = (pack.get("physics") or {}).get(action_id)
    if isinstance(physics, list):
        for rule in physics:
            expr = str(rule.get("expr") or "")
            if expr and not expr_holds(expr, ctx):
                return _v("VETO", "R2_PHYSICS", str(rule.get("explanation") or expr))
    elif isinstance(physics, dict) and physics.get("expr"):
        if not expr_holds(str(physics["expr"]), ctx):
            return _v("VETO", "R2_PHYSICS", str(physics.get("explanation") or physics["expr"]))

    running = _RUNNING.get(device, set()) if device else set()
    if device and running:
        return _v("REQUIRE_HUMAN", "R3_CONFLICT", f"active actions on {device}: {sorted(running)}")

    if device and action_id:
        now = time.time()
        key = (device, action_id)
        hits = [t for t in _RATE.get(key, []) if now - t < 600]
        if len(hits) >= 2:
            return _v("REQUIRE_HUMAN", "R4_RATE_LIMIT", "≤2 same action/device per 10 min")
        hits.append(now)
        _RATE[key] = hits

    irrev = pack.get("irreversible") or {}
    if action_id in irrev or (isinstance(physics, dict) and physics.get("irreversible")):
        expl = ""
        if isinstance(irrev.get(action_id), dict):
            expl = str(irrev[action_id].get("explanation") or "")
        return _v("REQUIRE_HUMAN", "R5_IRREVERSIBLE", expl or "irreversible action")

    if confidence < 0.7:
        return _v("REQUIRE_HUMAN", "R6_LOW_CONFIDENCE", f"confidence={confidence}")

    task_type = str(action.get("task_type") or "")
    skip_fresh = action_id in WHITELIST_NO_FRESH_DATA or task_type in SENSOR_TASK_TYPES or bool(action.get("freshness_exempt"))

    if _kill_switch():
        return _v("VETO", "R8_KILL_SWITCH", "GLOBAL_AUTOMATION_DISABLED")

    if not skip_fresh:
        triggered: list[GuardrailVerdict] = []
        for code in devices:
            nested = ctx.get(code) if isinstance(ctx.get(code), dict) else {}
            flags = set(nested.get("flags") or ctx.get(f"{code}.flags") or action.get("quality_flags") or [])
            if flags & BLOCKING_FLAGS:
                triggered.append(
                    GuardrailVerdict("R7_DATA_QUALITY", "VETO", f"{code} blocking flags {sorted(flags & BLOCKING_FLAGS)}")
                )
        ratio = _fresh_ratio()
        if (
            ratio is not None
            and ratio < 0.8
            and action_id in {"STOP_PRODUCTION_LINE", "INCREASE_MOTOR_LOAD", "DECREASE_MOTOR_LOAD", "VENTILATE_AREA", "EVACUATE_AREA"}
        ):
            triggered.append(
                GuardrailVerdict("R7_DATA_QUALITY", "VETO", f"tỉ lệ thiết bị FRESH={ratio:.0%} < 80%")
            )
        for code in devices:
            nested = ctx.get(code) if isinstance(ctx.get(code), dict) else {}
            level = str(nested.get("freshness") or ctx.get(f"{code}.freshness") or action.get("freshness") or "FRESH")
            if level == "OFFLINE":
                triggered.append(GuardrailVerdict("R9_DATA_FRESHNESS", "VETO", f"{code} is OFFLINE"))
            elif level == "STALE":
                triggered.append(GuardrailVerdict("R9_DATA_FRESHNESS", "REQUIRE_HUMAN", f"{code} is STALE"))
            effective = str(nested.get("effective_level") or ctx.get(f"{code}.effective_level") or "")
            upstream_issues = nested.get("upstream_issues") or ctx.get(f"{code}.upstream_issues") or []
            if "OFFLINE" in effective or any("OFFLINE" in str(u) for u in upstream_issues):
                triggered.append(
                    GuardrailVerdict("R11_CASCADE_FAILURE", "VETO", f"{code} upstream is OFFLINE: {upstream_issues}")
                )
            elif "STALE" in effective or any("STALE" in str(u) for u in upstream_issues):
                triggered.append(
                    GuardrailVerdict("R11_CASCADE_FAILURE", "REQUIRE_HUMAN", f"{code} upstream is STALE: {upstream_issues}")
                )
        missing = list(action.get("missing_critical_inputs") or [])
        if not missing:
            missing = _missing_critical(devices)
        if missing:
            triggered.append(
                GuardrailVerdict(
                    "R10_MISSING_INPUT",
                    "VETO",
                    "Critical input unavailable: " + ", ".join(missing),
                )
            )
        if triggered:
            veto = next((t for t in triggered if t.verdict == "VETO"), None)
            pick = veto or triggered[0]
            extra = "; ".join(f"{t.rule}={t.verdict} ({t.explanation})" for t in triggered)
            return _v(pick.verdict, pick.rule, extra)

    return _v("ALLOW", "OK", "ok")


def _fresh_ratio() -> float | None:
    try:
        from common.devices import DeviceRegistry
    except Exception:
        return None
    store = get_hot_store()
    codes = list(DeviceRegistry.from_path().devices) or []
    if len(codes) < 4:
        return None
    levels: list[str] = []
    for code in codes:
        st = store.get_state(code) or {}
        if not st:
            continue
        levels.append(str((st.get("freshness") or {}).get("level") or "OFFLINE"))
    if len(levels) < 4:
        return None
    fresh = sum(1 for lv in levels if lv == "FRESH")
    return fresh / len(levels)


def _missing_critical(devices: list[str]) -> list[str]:
    store = get_hot_store()
    missing: list[str] = []
    for code in devices:
        st = store.get_state(code) or {}
        lv = str((st.get("freshness") or {}).get("level") or "FRESH")
        if code == "CONVEYOR_01" and lv in ("STALE", "OFFLINE"):
            missing.append("CONVEYOR_01.load")
    return missing
