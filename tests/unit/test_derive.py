"""Derived YAML: scalar registry + factory DeriveEngine."""

from __future__ import annotations

import pytest

from common.contracts import Quality, Record
from derive.engine import DeriveEngine, DeriveError
from ingestion.derived import DerivedError, DerivedRegistry


def _rec(**kwargs) -> Record:
    base = dict(
        entity_id="E1",
        event_time=1.0,
        ingestion_ts=1.0,
        signals={"temp_c": 20.0, "humidity": 50.0},
        quality=Quality(),
    )
    base.update(kwargs)
    return Record(**base)


def test_empty_registry_noop():
    r = DerivedRegistry({})
    rec = _rec()
    out = r.apply(rec)
    assert "dewpoint_c" not in out.signals


def test_test_cases_pass_on_load():
    spec = {
        "y": {
            "requires": ["x"],
            "expr": "x + 1",
            "sanity_range": [0, 100],
            "test_cases": [{"in": {"x": 2.0}, "out": 3.0, "tol": 0.01}],
        }
    }
    DerivedRegistry(spec)


def test_test_cases_fail_on_load():
    spec = {
        "y": {
            "requires": ["x"],
            "expr": "x + 1",
            "sanity_range": [0, 100],
            "test_cases": [{"in": {"x": 2.0}, "out": 99.0, "tol": 0.01}],
        }
    }
    with pytest.raises(DerivedError):
        DerivedRegistry(spec)


def test_runtime_out_of_range_flagged():
    spec = {
        "y": {
            "requires": ["x"],
            "expr": "x * 10",
            "sanity_range": [0, 5],
            "test_cases": [{"in": {"x": 0.1}, "out": 1.0, "tol": 0.01}],
        }
    }
    rec = DerivedRegistry(spec).apply(_rec(signals={"x": 9.0, "temp_c": 20.0, "humidity": 50.0}))
    assert "DERIVED_OUT_OF_RANGE" in rec.quality.flags
    assert "y" not in rec.signals


def test_missing_requires_skips():
    spec = {
        "y": {
            "requires": ["missing"],
            "expr": "missing + 1",
            "sanity_range": [0, 100],
            "test_cases": [{"in": {"missing": 1.0}, "out": 2.0, "tol": 0.0}],
        }
    }
    rec = DerivedRegistry(spec).apply(_rec())
    assert "y" not in rec.signals


def test_factory_yaml_load_and_cases():
    eng = DeriveEngine.load("domain_pack/derived.yaml")
    assert "vib_rms_1m" in eng.specs
    assert "motor_specific_current" in eng.specs
    r = eng.compute("vib_rms_1m", {"vibration": [3.0, 4.0]})
    assert r.value == pytest.approx(3.53553390593, abs=0.01)
    assert r.extra.get("iso_zone") == "C"


def test_vib_rms_sanity_gate():
    eng = DeriveEngine.load("domain_pack/derived.yaml")
    r = eng.compute("vib_rms_1m", {"vibration": [1e6]})
    assert "DERIVED_OUT_OF_RANGE" in r.flags


def test_need_two_test_cases():
    with pytest.raises(DeriveError):
        DeriveEngine(
            {
                "z": {
                    "expr": "1",
                    "sanity_range": [0, 2],
                    "test_cases": [{"in": {}, "out": 1.0, "tol": 0}],
                }
            }
        )


def test_out_of_range_not_written_to_store():
    from store.hot_store import HotStore, InMemoryBackend

    eng = DeriveEngine.load("domain_pack/derived.yaml")
    hs = HotStore(InMemoryBackend())
    hs.set_state("MOTOR_01", {"vibration": 1e6}, ts=1.0)
    hs.append_series("MOTOR_01", "vibration", 1.0, 1e6)
    eng.compute_all(hs, now=1.0)
    derived = hs.get_derived("MOTOR_01")
    assert "vib_rms_1m" not in derived
