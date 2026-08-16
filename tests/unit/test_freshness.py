"""Freshness classify + learned interval."""

from __future__ import annotations

from common.devices import DeviceRegistry
from common.freshness import IntervalTracker, classify
from common.freshness import Freshness


def test_classify_levels():
    interval = 1.0
    assert classify(0.0, interval) == "FRESH"
    assert classify(3.0, interval) == "FRESH"
    assert classify(3.01, interval) == "AGING"
    assert classify(10.0, interval) == "AGING"
    assert classify(10.01, interval) == "STALE"
    assert classify(60.0, interval) == "STALE"
    assert classify(60.01, interval) == "OFFLINE"
    assert classify(1e9, interval) == "OFFLINE"


def test_classify_zero_interval_falls_back():
    assert classify(2.0, 0.0) == "FRESH"


def test_freshness_dataclass():
    fr = Freshness(age_s=1.2, level="FRESH", last_seen=100.0, expected_interval_s=1.0)
    d = fr.to_dict()
    assert d["level"] == "FRESH"
    assert d["age_s"] == 1.2


def test_tracker_offline_until_seen():
    reg = DeviceRegistry.from_path("domain_pack/devices.yaml")
    tr = IntervalTracker(registry=reg)
    fr = tr.freshness("MOTOR_01", now=1000.0)
    assert fr.level == "OFFLINE"
    assert fr.expected_interval_s == 1.0


def test_tracker_fresh_after_observe():
    tr = IntervalTracker()
    tr.observe("MOTOR_01", 100.0)
    fr = tr.freshness("MOTOR_01", now=101.0)
    assert fr.level == "FRESH"
    assert fr.age_s == 1.0
    assert fr.last_seen == 100.0


def test_tracker_stale_when_silent():
    tr = IntervalTracker()
    tr.observe("PROBE_01", 100.0)
    fr = tr.freshness("PROBE_01", now=150.0)
    assert fr.level == "STALE"
    fr2 = tr.freshness("PROBE_01", now=200.0)
    assert fr2.level == "OFFLINE"


def test_learned_interval_median():
    tr = IntervalTracker()
    t = 0.0
    for _ in range(12):
        t += 2.0
        tr.observe("LINE_01", t)
    assert tr.expected_interval_s("LINE_01") == 2.0


def test_device_registry_six_factory_devices():
    reg = DeviceRegistry.from_path("domain_pack/devices.yaml")
    assert set(reg.devices) == {
        "MOTOR_01",
        "LINE_01",
        "CONVEYOR_01",
        "PRESS_01",
        "GAS_01",
        "PROBE_01",
    }
    motor = reg.get("MOTOR_01")
    assert motor is not None
    assert "vibration" in motor.metrics
    assert motor.metrics["vibration"].warn_threshold == 2.8
    bounds = reg.quality_bounds()
    assert bounds["MOTOR_01:vibration"] == (0.0, 20.0)
    assert bounds["PROBE_01:temperature"] == (0.0, 1200.0)
    assert bounds["temperature"] == (0.0, 1200.0)
