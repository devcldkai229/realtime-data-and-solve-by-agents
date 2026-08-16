"""Nine guardrail rules: one pass and one fail each."""

from __future__ import annotations

import time

from common.config import settings
from control.guardrail import check_all, mark_running, reset_state
from store.hot_store import get_hot_store


def setup_function() -> None:
    reset_state()
    settings.GLOBAL_AUTOMATION_DISABLED = False


def _fresh(code: str = "MOTOR_01") -> None:
    get_hot_store().set_state(
        code,
        {"temperature": 50.0, "vibration": 1.0, "current": 15.0},
        time.time(),
        freshness={"age_s": 1.0, "level": "FRESH", "flags": []},
    )
    get_hot_store().set_derived(code, {"vib_rms_1m": {"value": 1.0}})


def test_r1_allowlist_fail():
    v = check_all({"action_id": "LAUNCH_ROCKET", "device_code": "MOTOR_01"})
    assert v.verdict == "VETO"
    assert "R1" in v.rule


def test_r1_allowlist_pass():
    _fresh()
    v = check_all({"action_id": "CREATE_WORK_ORDER", "device_code": "MOTOR_01", "devices": ["MOTOR_01"]})
    assert v.verdict == "ALLOW"


def test_r2_physics_fail():
    get_hot_store().set_state(
        "MOTOR_01",
        {"temperature": 90.0},
        time.time(),
        freshness={"age_s": 1.0, "level": "FRESH"},
    )
    get_hot_store().set_derived("MOTOR_01", {"vib_rms_1m": {"value": 1.0}})
    v = check_all(
        {
            "action_id": "INCREASE_MOTOR_LOAD",
            "device_code": "MOTOR_01",
            "devices": ["MOTOR_01"],
        }
    )
    assert v.verdict == "VETO"
    assert "R2" in v.rule


def test_r2_physics_pass():
    _fresh()
    v = check_all(
        {
            "action_id": "INCREASE_MOTOR_LOAD",
            "device_code": "MOTOR_01",
            "devices": ["MOTOR_01"],
            "confidence": 1.0,
        }
    )
    assert v.verdict == "ALLOW"


def test_r3_conflict_fail():
    _fresh()
    mark_running("MOTOR_01", "CREATE_WORK_ORDER")
    v = check_all({"action_id": "SEND_NOTIFICATION", "device_code": "MOTOR_01", "devices": ["MOTOR_01"]})
    assert v.verdict == "REQUIRE_HUMAN"
    assert "R3" in v.rule


def test_r3_conflict_pass():
    _fresh()
    v = check_all({"action_id": "SEND_NOTIFICATION", "device_code": "MOTOR_01", "devices": ["MOTOR_01"]})
    assert v.verdict == "ALLOW"


def test_r4_rate_limit_fail():
    _fresh()
    a = {"action_id": "SEND_NOTIFICATION", "device_code": "MOTOR_01", "devices": ["MOTOR_01"]}
    assert check_all(a).verdict == "ALLOW"
    assert check_all(a).verdict == "ALLOW"
    v = check_all(a)
    assert v.verdict == "REQUIRE_HUMAN"
    assert "R4" in v.rule


def test_r4_rate_limit_pass():
    _fresh()
    v = check_all({"action_id": "SEND_NOTIFICATION", "device_code": "MOTOR_01", "devices": ["MOTOR_01"]})
    assert v.verdict == "ALLOW"


def test_r5_irreversible_fail():
    _fresh("LINE_01")
    v = check_all({"action_id": "STOP_PRODUCTION_LINE", "device_code": "LINE_01", "devices": ["LINE_01"]})
    assert v.verdict == "REQUIRE_HUMAN"
    assert "R5" in v.rule


def test_r5_irreversible_pass():
    _fresh()
    v = check_all({"action_id": "SEND_NOTIFICATION", "device_code": "MOTOR_01", "devices": ["MOTOR_01"]})
    assert v.verdict == "ALLOW"


def test_r6_low_confidence_fail():
    _fresh()
    v = check_all(
        {"action_id": "SEND_NOTIFICATION", "device_code": "MOTOR_01", "devices": ["MOTOR_01"], "confidence": 0.5}
    )
    assert v.verdict == "REQUIRE_HUMAN"
    assert "R6" in v.rule


def test_r6_low_confidence_pass():
    _fresh()
    v = check_all(
        {"action_id": "SEND_NOTIFICATION", "device_code": "MOTOR_01", "devices": ["MOTOR_01"], "confidence": 0.9}
    )
    assert v.verdict == "ALLOW"


def test_r7_data_quality_fail():
    get_hot_store().set_state(
        "MOTOR_01",
        {"temperature": 50.0},
        time.time(),
        freshness={"age_s": 1.0, "level": "FRESH", "flags": ["OUT_OF_RANGE"]},
    )
    v = check_all({"action_id": "CREATE_WORK_ORDER", "device_code": "MOTOR_01", "devices": ["MOTOR_01"]})
    assert v.verdict == "VETO"
    assert "R7" in v.rule


def test_r7_data_quality_pass():
    _fresh()
    v = check_all({"action_id": "SEND_NOTIFICATION", "device_code": "MOTOR_01", "devices": ["MOTOR_01"]})
    assert v.verdict == "ALLOW"


def test_r8_kill_switch_fail():
    _fresh()
    settings.GLOBAL_AUTOMATION_DISABLED = True
    try:
        v = check_all({"action_id": "SEND_NOTIFICATION", "device_code": "MOTOR_01", "devices": ["MOTOR_01"]})
        assert v.verdict == "VETO"
        assert "R8" in v.rule
    finally:
        settings.GLOBAL_AUTOMATION_DISABLED = False


def test_r8_kill_switch_pass():
    _fresh()
    settings.GLOBAL_AUTOMATION_DISABLED = False
    v = check_all({"action_id": "SEND_NOTIFICATION", "device_code": "MOTOR_01", "devices": ["MOTOR_01"]})
    assert v.verdict == "ALLOW"


def test_r9_stale_require_human():
    get_hot_store().set_state(
        "GAS_01",
        {"gas": 20.0},
        time.time(),
        freshness={"age_s": 90.0, "level": "STALE"},
    )
    v = check_all({"action_id": "CREATE_WORK_ORDER", "device_code": "GAS_01", "devices": ["GAS_01"]})
    assert v.verdict == "REQUIRE_HUMAN"
    assert v.rule == "R9_DATA_FRESHNESS"


def test_r9_offline_veto():
    get_hot_store().set_state(
        "GAS_01",
        {"gas": 20.0},
        time.time(),
        freshness={"age_s": 400.0, "level": "OFFLINE"},
    )
    v = check_all({"action_id": "CREATE_WORK_ORDER", "device_code": "GAS_01", "devices": ["GAS_01"]})
    assert v.verdict == "VETO"
    assert v.rule == "R9_DATA_FRESHNESS"


def test_r9_fresh_pass():
    get_hot_store().set_state(
        "GAS_01",
        {"gas": 20.0},
        time.time(),
        freshness={"age_s": 1.0, "level": "FRESH"},
    )
    v = check_all({"action_id": "SEND_NOTIFICATION", "device_code": "GAS_01", "devices": ["GAS_01"]})
    assert v.verdict == "ALLOW"


def test_whitelist_send_notification_when_stale():
    get_hot_store().set_state(
        "CONVEYOR_01",
        {"load": 210.0, "speed": 1.0},
        time.time(),
        freshness={"age_s": 40.0, "level": "STALE"},
    )
    v = check_all({"action_id": "SEND_NOTIFICATION", "device_code": "CONVEYOR_01", "devices": ["CONVEYOR_01"]})
    assert v.verdict == "ALLOW"


def test_r10_missing_input_veto():
    get_hot_store().set_state(
        "CONVEYOR_01",
        {"load": 210.0},
        time.time(),
        freshness={"age_s": 20.0, "level": "STALE"},
    )
    v = check_all(
        {
            "action_id": "CREATE_WORK_ORDER",
            "device_code": "CONVEYOR_01",
            "devices": ["CONVEYOR_01"],
            "missing_critical_inputs": ["CONVEYOR_01.load"],
        }
    )
    assert v.verdict == "VETO"
    assert any(x in v.rule for x in ("R10", "R9", "R7"))


def test_sensor_check_exempt():
    get_hot_store().set_state(
        "CONVEYOR_01",
        {"load": 210.0},
        time.time(),
        freshness={"age_s": 20.0, "level": "STALE"},
    )
    v = check_all(
        {
            "action_id": "CREATE_WORK_ORDER",
            "device_code": "CONVEYOR_01",
            "devices": ["CONVEYOR_01"],
            "task_type": "SENSOR_CHECK",
        }
    )
    assert v.verdict == "ALLOW"
