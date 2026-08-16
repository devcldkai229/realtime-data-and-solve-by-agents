from api.ws_hub import should_drop, MAX_BUFFER


def test_backpressure_drop_over_1mb() -> None:
    assert should_drop(MAX_BUFFER, 1) is True
    assert should_drop(0, 100) is False


def test_subscribe_filter_delta_keys() -> None:
    from api.ws_hub import _delta

    a = _delta(1, {"entity_id": "e1", "value": 1, "ts": 1})
    b = _delta(1, {"entity_id": "e1", "value": 1, "ts": 2})
    assert a.get("value") == 1
    assert "value" not in b
    assert b.get("entity_id") == "e1"


def test_telemetry_frame_subscribe_one_full_device() -> None:
    from api.factory_snapshot import telemetry_frame

    empty = telemetry_frame(set())
    assert empty["device"] is None
    assert len(empty["others"]) == 6
    for row in empty["others"]:
        assert "metrics" not in row
        assert "freshness" in row

    frame = telemetry_frame({"MOTOR_01"})
    assert frame["device"]["code"] == "MOTOR_01"
    assert "metrics" in frame["device"]
    assert all(o["code"] != "MOTOR_01" for o in frame["others"])
    assert len(frame["others"]) == 5
    assert "metrics" not in frame["others"][0]
    assert "risk" in (frame.get("kpis") or {})
    assert "states" not in frame



def test_backpressure_drop_over_1mb() -> None:
    assert should_drop(MAX_BUFFER, 1) is True
    assert should_drop(0, 100) is False


def test_subscribe_filter_delta_keys() -> None:
    from api.ws_hub import _delta

    a = _delta(1, {"entity_id": "e1", "value": 1, "ts": 1})
    b = _delta(1, {"entity_id": "e1", "value": 1, "ts": 2})
    assert a.get("value") == 1
    assert "value" not in b
    assert b.get("entity_id") == "e1"
