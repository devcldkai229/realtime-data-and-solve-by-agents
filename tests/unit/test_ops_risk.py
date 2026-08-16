from api.ops_risk import ops_risk


def test_ops_risk_normal_when_fresh_ok() -> None:
    devices = {
        "MOTOR_01": {
            "freshness": {"level": "FRESH"},
            "metrics": {"vibration": {"value": 1.0, "severity": "ok"}},
        }
    }
    out = ops_risk(devices, {})
    assert out["level"] == "NORMAL"
    assert out["score"] == 0
    assert out["contributors"] == []


def test_ops_risk_stale_and_zone_c() -> None:
    devices = {
        "MOTOR_01": {
            "freshness": {"level": "STALE"},
            "metrics": {"vibration": {"value": 3.1, "severity": "warn"}},
        },
        "GAS_01": {"freshness": {"level": "FRESH"}, "metrics": {}},
    }
    out = ops_risk(devices, {"GAS_01": {"gas_rate_of_rise": 6.0}})
    assert out["score"] >= 30
    assert out["level"] in ("WATCH", "WARNING", "CRITICAL")
    devices_hit = {c["device"] for c in out["contributors"]}
    assert "MOTOR_01" in devices_hit
    assert "GAS_01" in devices_hit
