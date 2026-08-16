"""In-process mesh: correlator → router → agents → guardrail → decision."""

from __future__ import annotations

import json
import logging
import os
import sys
import time
from typing import Any

from common.config import settings
from common.contracts import AgentMessage, AnomalyEvent, Decision, Incident
from common.kafka_io import BatchConsumer, SafeProducer, make_consumer

from agent.ag1_diagnose import DiagnoseAgent
from agent.ag2_plan import PlanAgent
from agent.ag3_critic import CriticAgent
from agent.ag4_analyst import AnalystAgent
from agent.budget import Budget, BudgetExceeded
from agent.correlator import Correlator
from agent.fallback import decide as fallback_decide
from agent.guardrail import apply_guardrails
from agent.incident_log import record as log_incident
from agent.router import depth_for

log = logging.getLogger("agent.mesh")
ANOMALY = "iot.anomaly"
DECISION = "iot.decision"


def _kafka_produce_enabled() -> bool:
    return os.environ.get("KAFKA_PRODUCE", "1").lower() not in ("0", "false", "no")


def handle_incident(
    incident: Incident,
    *,
    force_critic: bool = False,
    force_actions: list[dict[str, Any]] | None = None,
    budget: Budget | None = None,
) -> Decision:
    assert settings.AG3_PROVIDER != settings.AG2_PROVIDER
    b = budget or Budget()
    depth = depth_for(incident)
    engine = "HEURISTIC"
    actions: list[dict[str, Any]] = []
    msg = AgentMessage(incident_id=incident.incident_id, claims=[])

    try:
        if force_actions is not None:
            actions = list(force_actions)
            engine = "HEURISTIC_FALLBACK"
        elif depth == "L0":
            fb = fallback_decide(incident)
            engine = fb.engine
            actions = list(fb.actions)
        else:
            if depth in ("L2", "L3") and incident.rca_confidence <= 0.85:
                DiagnoseAgent(settings.LLM_PROVIDER, b).run(msg, incident)
            plan = PlanAgent(settings.AG2_PROVIDER, b).run(msg, incident)
            actions = list((plan.proposal or {}).get("actions") or [])
            engine = "HEURISTIC_FALLBACK" if settings.LLM_PROVIDER == "heuristic" else plan.model
            one_step = len(actions) == 1 and not incident.irreversible
            need_critic = depth == "L3" or force_critic or (depth == "L2" and not one_step)
            if need_critic:
                critic = CriticAgent(settings.AG3_PROVIDER, b).run(plan, incident)
                if (critic.proposal or {}).get("verdict") == "REJECT":
                    fb = fallback_decide(incident)
                    engine = fb.engine
                    actions = list(fb.actions)
                    incident.flags = list(incident.flags) + ["CRITIC_REJECT"]
        b.check()
    except BudgetExceeded:
        incident.flags = list(incident.flags) + ["BUDGET_EXCEEDED"]
        fb = fallback_decide(incident)
        engine = fb.engine
        actions = list(fb.actions)

    guarded = apply_guardrails(actions, incident)
    if "BUDGET_EXCEEDED" in incident.flags:
        for g in guarded:
            g.setdefault("flags", []).append("BUDGET_EXCEEDED")
    return Decision(
        incident_id=incident.incident_id,
        engine=engine,
        actions=guarded,
        extra={"depth": depth, "flags": list(incident.flags)},
    )


def handle_dq(incident: Incident) -> AgentMessage:
    return AnalystAgent(settings.LLM_PROVIDER, Budget()).run(
        AgentMessage(incident_id=incident.incident_id, claims=[], proposal={"mode": "DQ"}),
        incident,
    )


def anomaly_from_dict(d: dict[str, Any]) -> AnomalyEvent:
    extra = d.get("extra") if isinstance(d.get("extra"), dict) else {}
    return AnomalyEvent(
        entity_id=str(d.get("entity_id") or ""),
        signal=str(d.get("signal") or ""),
        detector=str(d.get("detector") or ""),
        severity=str(d.get("severity") or "WATCH"),
        score=float(d.get("score") or 0.0),
        event_time=float(d.get("event_time") or time.time()),
        emitted_at=float(d.get("emitted_at") or 0.0),
        extra=dict(extra),
        scope=str(d.get("scope") or "ENTITY"),
    )


def dispatch_anomaly(
    ev: AnomalyEvent,
    correlator: Correlator,
    producer: SafeProducer | None = None,
) -> Decision | None:
    if not ev.entity_id:
        return None
    inc = correlator.ingest(ev)
    if inc is None:
        return None
    inc.rca_primary = inc.rca_primary or ev.signal or ev.detector
    d = handle_incident(inc)
    log_incident(inc, d)
    payload = d.to_dict()
    if producer is not None and _kafka_produce_enabled():
        try:
            producer.produce(
                DECISION,
                value=json.dumps(payload).encode(),
                key=(inc.incident_id or inc.entity_id).encode(),
            )
        except Exception as e:
            log.warning("decision produce skipped: %s", e)
    try:
        from api.state_store import publish as redis_pub
        from api.state_store import DECISION_CH

        redis_pub(DECISION_CH, payload)
    except Exception as e:
        log.debug("redis publish skipped: %s", e)
    return d


def run_forever() -> None:
    logging.basicConfig(level=logging.INFO)
    corr = Correlator()
    producer = SafeProducer()
    consumer = make_consumer(
        os.environ.get("MESH_GROUP", "agent-mesh"),
        [ANOMALY],
        **{"auto.offset.reset": os.environ.get("KAFKA_OFFSET", "latest")},
    )
    batch = BatchConsumer(consumer)

    def handler(msgs) -> None:
        for m in msgs:
            try:
                body = json.loads(m.value() or b"{}")
            except (ValueError, TypeError):
                continue
            if not isinstance(body, dict):
                continue
            dispatch_anomaly(anomaly_from_dict(body), corr, producer)

    log.info("mesh consuming %s", ANOMALY)
    try:
        while True:
            batch.process_and_commit(handler, producer.flush, n=100, timeout=1.0)
    finally:
        producer.flush()
        consumer.close()


def run_once() -> None:
    inc = Incident(
        incident_id="mesh-idle",
        entity_id="demo",
        severity="WATCH",
        rca_confidence=0.9,
        rca_primary="unknown",
    )
    d = handle_incident(inc)
    print(json.dumps(d.to_dict(), ensure_ascii=False))
    if _kafka_produce_enabled():
        try:
            with SafeProducer() as p:
                p.produce(DECISION, value=json.dumps(d.to_dict()).encode(), key=b"mesh-idle")
        except Exception as e:
            log.warning("kafka produce skipped: %s", e)


def main() -> None:
    logging.basicConfig(level=logging.INFO)
    if "--once" in sys.argv:
        run_once()
        return
    run_forever()


if __name__ == "__main__":
    main()
