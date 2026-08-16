"""HotStore unit tests — in-memory backend."""

from __future__ import annotations

from store.hot_store import SERIES_MAXLEN, HotStore, InMemoryBackend


def test_set_get_state():
    hs = HotStore(InMemoryBackend())
    hs.set_state("MOTOR_01", {"current": 18.0, "vibration": 2.1}, ts=100.0, freshness={"level": "FRESH", "age_s": 1.0})
    st = hs.get_state("MOTOR_01")
    assert st["metrics"]["current"] == 18.0
    assert st["freshness"]["level"] == "FRESH"
    assert st["ts"] == 100.0
    hs.kill_sensor("MOTOR_01")
    hs.set_state("MOTOR_01", {"current": 99.0}, ts=200.0, freshness={"level": "FRESH", "age_s": 0})
    assert hs.get_state("MOTOR_01", refresh=False)["metrics"]["current"] == 18.0
    hs.revive_sensor("MOTOR_01")


def test_series_and_get_at():
    hs = HotStore(InMemoryBackend())
    hs.append_series("GAS_01", "gas", 10.0, 5.0)
    hs.append_series("GAS_01", "gas", 20.0, 8.0)
    hs.append_series("GAS_01", "gas", 30.0, 12.0)
    pts = hs.get_series("GAS_01", "gas", 15.0, 30.0)
    assert pts == [(20.0, 8.0), (30.0, 12.0)]
    assert hs.get_at("GAS_01", "gas", 21.0) == 8.0
    assert hs.get_at("GAS_01", "gas", 29.0) == 12.0


def test_series_maxlen():
    hs = HotStore(InMemoryBackend())
    for i in range(SERIES_MAXLEN + 50):
        hs.append_series("LINE_01", "voltage", float(i), 380.0)
    pts = hs.get_series("LINE_01", "voltage", 0.0, 1e9)
    assert len(pts) == SERIES_MAXLEN
    assert pts[0][0] == 50.0


def test_derived_roundtrip():
    hs = HotStore(InMemoryBackend())
    hs.set_derived("MOTOR_01", {"motor_specific_current": 0.09, "flags": []})
    d = hs.get_derived("MOTOR_01")
    assert d["motor_specific_current"] == 0.09


def test_idem_and_cache():
    hs = HotStore(InMemoryBackend())
    assert hs.put_idem("idem_a", "WO-1") == "WO-1"
    assert hs.put_idem("idem_a", "WO-2") == "WO-1"
    hs.set_cache("obs:MOTOR_01", {"ok": True})
    assert hs.get_cache("obs:MOTOR_01")["ok"] is True


def test_kill_visible_to_other_hotstore_on_same_backend():
    be = InMemoryBackend()
    api = HotStore(be)
    ingest = HotStore(be)
    api.set_state("CONVEYOR_01", {"load": 210.0}, ts=100.0, freshness={"level": "FRESH", "age_s": 0.0, "expected_interval_s": 1.0})
    api.kill_sensor("CONVEYOR_01")
    assert ingest.is_killed("CONVEYOR_01")
    ingest.set_state("CONVEYOR_01", {"load": 999.0}, ts=200.0, freshness={"level": "FRESH", "age_s": 0})
    assert ingest.get_state("CONVEYOR_01", refresh=False)["metrics"]["load"] == 210.0
    api.revive_sensor("CONVEYOR_01")
    assert not ingest.is_killed("CONVEYOR_01")

