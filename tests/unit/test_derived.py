"""Derived YAML: load-time test_cases and runtime sanity_range."""

from __future__ import annotations

import pytest

from common.contracts import Quality, Record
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


def test_test_cases_fail_fast():
    spec = {
        "y": {
            "requires": ["x"],
            "expr": "x + 1",
            "test_cases": [{"in": {"x": 2.0}, "out": 99.0, "tol": 0.01}],
        }
    }
    with pytest.raises(DerivedError, match="CÔNG THỨC SAI"):
        DerivedRegistry(spec)


def test_runtime_out_of_range_flagged_not_written():
    spec = {
        "y": {
            "requires": ["x"],
            "expr": "x * 10",
            "sanity_range": [0, 5],
            "test_cases": [{"in": {"x": 0.1}, "out": 1.0, "tol": 0.01}],
        }
    }
    reg = DerivedRegistry(spec)
    rec = _rec(signals={"x": 9.0})
    out = reg.apply(rec)
    assert "y" not in out.signals
    assert "DERIVED_OUT_OF_RANGE" in out.quality.flags


def test_runtime_in_range_written():
    spec = {
        "y": {
            "requires": ["x"],
            "expr": "x + 1",
            "sanity_range": [0, 100],
            "test_cases": [{"in": {"x": 2.0}, "out": 3.0, "tol": 0.01}],
        }
    }
    rec = DerivedRegistry(spec).apply(_rec(signals={"x": 2.0}))
    assert rec.signals["y"] == pytest.approx(3.0)


def test_missing_requires_skipped():
    spec = {
        "y": {
            "requires": ["x", "z"],
            "expr": "x + z",
            "sanity_range": [0, 100],
        }
    }
    rec = DerivedRegistry(spec).apply(_rec(signals={"x": 1.0}))
    assert "y" not in rec.signals
    assert "DERIVED_OUT_OF_RANGE" not in rec.quality.flags


def test_domain_pack_dewpoint_loads():
    reg = DerivedRegistry.from_path("domain_pack/derived.yaml")
    rec = reg.apply(_rec(signals={"temp_c": 20.0, "humidity": 50.0}))
    assert rec.signals["dewpoint_c"] == pytest.approx(9.25, abs=0.1)
