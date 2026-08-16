"""Test cascade failure detection."""

import pytest
from common.cascade import (
    get_upstream_chain,
    get_downstream_chain,
    analyze_cascade,
    impact_analysis,
    detect_anomalies,
)


def test_upstream_chain():
    # CONVEYOR depends on MOTOR depends on LINE
    chain = get_upstream_chain("CONVEYOR_01")
    assert "MOTOR_01" in chain
    assert "LINE_01" in chain


def test_downstream_chain():
    # LINE affects MOTOR affects CONVEYOR affects PRESS
    chain = get_downstream_chain("LINE_01")
    assert "MOTOR_01" in chain
    assert "CONVEYOR_01" in chain


def test_cascade_propagation():
    # LINE_01 is OFFLINE, MOTOR_01 is FRESH
    # But MOTOR_01 should be DEGRADED because upstream is OFFLINE
    device_states = {
        "LINE_01": {"freshness": {"level": "OFFLINE", "age_s": 1000}},
        "MOTOR_01": {"freshness": {"level": "FRESH", "age_s": 1}},
        "CONVEYOR_01": {"freshness": {"level": "FRESH", "age_s": 1}},
    }
    
    cascade = analyze_cascade(device_states)
    
    # LINE_01 itself is not degraded (it's just offline)
    assert cascade["LINE_01"].own_level == "OFFLINE"
    assert cascade["LINE_01"].is_degraded is False
    
    # MOTOR_01 is degraded because LINE_01 is offline
    assert cascade["MOTOR_01"].own_level == "FRESH"
    assert cascade["MOTOR_01"].is_degraded is True
    assert "LINE_01:OFFLINE" in cascade["MOTOR_01"].upstream_issues
    assert "UPSTREAM_OFFLINE" in cascade["MOTOR_01"].effective_level
    
    # CONVEYOR_01 is degraded because MOTOR_01 depends on LINE_01
    assert cascade["CONVEYOR_01"].is_degraded is True
    assert any("LINE_01" in issue or "MOTOR_01" in issue for issue in cascade["CONVEYOR_01"].upstream_issues)


def test_impact_analysis():
    impact = impact_analysis("LINE_01")
    
    assert impact["severity"] == "CRITICAL"
    assert "MOTOR_01" in impact["affected_downstream"]
    assert len(impact["recommended_actions"]) > 0


def test_anomaly_detection():
    # MOTOR_01 is OFFLINE but CONVEYOR_01 is FRESH — anomaly!
    device_states = {
        "LINE_01": {"freshness": {"level": "FRESH", "age_s": 1}},
        "MOTOR_01": {"freshness": {"level": "OFFLINE", "age_s": 1000}},
        "CONVEYOR_01": {"freshness": {"level": "FRESH", "age_s": 1}, "metrics": {"speed": 1.0}},
    }
    
    anomalies = detect_anomalies(device_states)
    
    assert len(anomalies) >= 1
    assert any(a["type"] == "IMPOSSIBLE_STATE" for a in anomalies)


def test_no_cascade_when_all_fresh():
    device_states = {
        "LINE_01": {"freshness": {"level": "FRESH", "age_s": 1}},
        "MOTOR_01": {"freshness": {"level": "FRESH", "age_s": 1}},
        "CONVEYOR_01": {"freshness": {"level": "FRESH", "age_s": 1}},
    }
    
    cascade = analyze_cascade(device_states)
    
    assert all(not r.is_degraded for r in cascade.values())
