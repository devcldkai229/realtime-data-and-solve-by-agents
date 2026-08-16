"""Scenario 4: sensor signal loss, UNAVAILABLE derived, re-plan, no fabrication."""

from __future__ import annotations

import asyncio
import time

from agents.ag0_supervisor import Supervisor
from agents.ag1_observer import Observer
from agents.ag5_action import Action
from common.freshness import classify
from derive.engine import DeriveEngine
from control.guardrail import reset_state
from store.hot_store import InMemoryBackend, get_hot_store


def teardown_function() -> None:
    reset_state()
    hot = get_hot_store()
    for c in list(hot.killed_sensors()):
        hot.revive_sensor(c)
    if isinstance(hot.backend, InMemoryBackend):
        hot.backend.series.clear()
        hot.backend.state.clear()
        hot.backend.derived.clear()
        hot.backend.killed.clear()


def _seed_line(*, conveyor_level: str = "FRESH", conveyor_age: float = 1.0) -> None:
    hot = get_hot_store()
    now = time.time()
    ingest = now if conveyor_level == "FRESH" else now - conveyor_age
    specs = {
        "MOTOR_01": {"current": 18.0, "vibration": 2.1, "temperature": 68.0},
        "LINE_01": {"voltage": 380.0, "current": 50.0},
        "CONVEYOR_01": {"speed": 0.98, "load": 210.0},
        "PRESS_01": {"pressure": 7.0},
        "GAS_01": {"gas": 12.0},
        "PROBE_01": {"temperature": 840.0},
    }
    for code, metrics in specs.items():
        ts = now
        fr = {"level": "FRESH", "age_s": 0.5, "ingest_ts": now, "expected_interval_s": 1.0}
        if code == "CONVEYOR_01":
            fr = {
                "level": conveyor_level,
                "age_s": conveyor_age,
                "ingest_ts": ingest,
                "expected_interval_s": 1.0,
            }
            ts = ingest
        hot.set_state(code, metrics, ts, freshness=fr)
        for k, v in metrics.items():
            hot.append_series(code, k, ts, v)


def test_freshness_sequence_after_kill():
    hot = get_hot_store()
    _seed_line()
    for c in list(hot.killed_sensors()):
        hot.revive_sensor(c)
    _seed_line()
    hot.kill_sensor("CONVEYOR_01")
    info = hot._killed["CONVEYOR_01"]
    info["interval"] = 1.0
    info["age_s"] = 0.0
    now = time.time()
    info["at"] = now - 2.0
    assert hot.get_state("CONVEYOR_01")["freshness"]["level"] == "FRESH"
    info["at"] = now - 5.0
    assert hot.get_state("CONVEYOR_01")["freshness"]["level"] == "AGING"
    info["at"] = now - 20.0
    assert hot.get_state("CONVEYOR_01")["freshness"]["level"] == "STALE"
    info["at"] = now - 70.0
    assert hot.get_state("CONVEYOR_01")["freshness"]["level"] == "OFFLINE"
    assert hot.get_state("MOTOR_01")["freshness"]["level"] == "FRESH"
    hot.revive_sensor("CONVEYOR_01")


def test_kill_does_not_accept_new_state():
    hot = get_hot_store()
    _seed_line()
    hot.kill_sensor("CONVEYOR_01")
    hot.set_state("CONVEYOR_01", {"load": 999.0, "speed": 9.0}, time.time(), freshness={"level": "FRESH", "age_s": 0})
    st = hot.get_state("CONVEYOR_01", refresh=False)
    assert st["metrics"]["load"] == 210.0
    hot.revive_sensor("CONVEYOR_01")


def test_motor_specific_current_unavailable_not_old_value():
    _seed_line(conveyor_level="STALE", conveyor_age=25.0)
    eng = DeriveEngine.load("domain_pack/derived.yaml")
    hot = get_hot_store()
    by = eng.compute_all(hot, now=time.time())
    msc = (by.get("MOTOR_01") or {}).get("motor_specific_current")
    assert msc is not None
    assert msc.status == "UNAVAILABLE"
    assert msc.value is None
    stored = (hot.get_derived("MOTOR_01") or {}).get("motor_specific_current")
    assert isinstance(stored, dict)
    assert stored.get("status") == "UNAVAILABLE"
    assert stored.get("value") is None
    assert any("CONVEYOR_01" in str(x) for x in (stored.get("missing_inputs") or [stored.get("reason")]))
    gap = (by.get("LINE_01") or {}).get("line_motor_current_gap")
    assert gap is not None and gap.status != "UNAVAILABLE"
    est = (hot.get_derived("CONVEYOR_01") or {}).get("conveyor_load_estimated")
    assert isinstance(est, dict) and est.get("status") == "ESTIMATED"


def test_observer_no_current_conveyor_claims_when_stale():
    _seed_line(conveyor_level="STALE", conveyor_age=47.0)
    obs = Observer()
    out = asyncio.run(
        obs.run({"devices": ["CONVEYOR_01"], "intent": "SENSOR_LOSS", "expand_related": True})
    )
    assert "mất tín hiệu" in (out.get("summary") or "").lower() or "STALE" in (out.get("summary") or "")
    for c in out.get("claims") or []:
        ref = str((c.get("evidence") or {}).get("ref") or "")
        assert "CONVEYOR_01:" not in ref
    assert "giá trị cuối" in (out.get("summary") or "").lower() or "Giá trị cuối" in (out.get("summary") or "")


def test_supervisor_sensor_loss_intent():
    plan = Supervisor().parse_task("CONVEYOR_01 không có dữ liệu, đánh giá tình hình dây chuyền và đề xuất xử lý.")
    assert plan["intent"] == "SENSOR_LOSS"
    assert "CONVEYOR_01" in plan["target_devices"]
    assert "AG5_ACTION" in plan["required_agents"]


def test_ag5_replan_when_guardrail_blocks():
    _seed_line(conveyor_level="STALE", conveyor_age=47.0)
    act = Action()
    out = asyncio.run(act.run({"kind": "SENSOR_LOSS", "device_code": "CONVEYOR_01"}))
    assert out.get("replan") is True
    assert out.get("guardrail")
    assert out.get("incident")
    assert str(out.get("status")) == "REPLAN_SENSOR_LOSS"


def test_slope_resets_after_revive():
    hot = get_hot_store()
    _seed_line()
    t0 = time.time() - 120
    for i in range(10):
        hot.append_series("PROBE_01", "temperature", t0 + i * 10, 800.0 + i * 50)
    hot.kill_sensor("PROBE_01")
    hot.revive_sensor("PROBE_01")
    pts = hot.get_series("PROBE_01", "temperature", t0, time.time())
    assert all(t >= hot.trend_reset_ts("PROBE_01") for t, _ in pts)


def test_classify_matches_scenario_table():
    assert classify(2.0, 1.0) == "FRESH"
    assert classify(5.0, 1.0) == "AGING"
    assert classify(20.0, 1.0) == "STALE"
    assert classify(70.0, 1.0) == "OFFLINE"
