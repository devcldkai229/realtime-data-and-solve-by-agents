"""Unit tests for GĐ 11 agent mesh."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

import numpy as np

from ai.dq_engine import evaluate, should_escalate
from common.config import settings
from common.contracts import AgentMessage, Incident

from agent.fallback import decide
from agent.guardrail import check_action
from agent.mesh import handle_incident
from agent.router import replay_depths, synthetic_incidents


def test_ag2_provider_differs_from_ag3() -> None:
    assert settings.AG2_PROVIDER != settings.AG3_PROVIDER


def test_router_l0_band() -> None:
    d = replay_depths(200, seed=11)
    tot = sum(d.values())
    l0 = d["L0"] / tot
    assert 0.55 <= l0 <= 0.75, d
    assert d["L1"] > 0 and d["L2"] > 0 and d["L3"] > 0


def test_guardrail_veto_misting_while_raining() -> None:
    inc = Incident(entity_id="farm-x", rain_mmh=12.0, quality_ratio=1.0)
    g = check_action("EXEC_MISTING", inc)
    assert g["verdict"] == "VETO"
    assert g["rule"] == "NO_MISTING_WHEN_RAINING"


def test_claims_require_evidence_ref() -> None:
    schema = json.loads(
        (Path("contracts") / "agent_message.schema.json").read_text(encoding="utf-8")
    )
    req = schema["properties"]["claims"]["items"]["properties"]["evidence"]["required"]
    assert "ref" in req
    with pytest.raises(ValueError):
        AgentMessage(claims=[{"statement": "x", "evidence": {}}]).validate_claims()
    d = handle_incident(synthetic_incidents(1)[0], force_critic=True)
    for a in d.actions:
        assert a.get("action_id")


def test_fallback_no_llm() -> None:
    inc = Incident(
        incident_id="fb-1",
        entity_id="e",
        severity="CRITICAL",
        rain_mmh=20.0,
        rca_primary="rain",
    )
    dec = decide(inc)
    assert dec.engine == "HEURISTIC_FALLBACK"
    assert dec.actions
    assert dec.actions[0]["action_id"] == "EXEC_DRAINAGE_PUMPS"


def test_dq_engine_escalate_gate() -> None:
    assert should_escalate(n_entities=3)
    assert should_escalate(new_fields=["x"])
    assert should_escalate(psi_value=0.3, psi_duration_min=11)
    assert not should_escalate(n_entities=1, psi_value=0.1)
    ev = evaluate(np.ones(50), np.ones(50) * 2, n_entities=1)
    assert ev["type"] == "DQ_EVENT"
    assert "psi" in ev


def test_guardrail_r1_unknown_action() -> None:
    g = check_action("HACK_THE_PLANET", Incident(quality_ratio=1.0))
    assert g["verdict"] == "VETO"
    assert g["rule"] == "R1"
