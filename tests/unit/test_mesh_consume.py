"""Mesh anomaly handler without Kafka."""

from __future__ import annotations

from common.contracts import AnomalyEvent

from agent.correlator import Correlator
from agent.incident_log import get_logged
from agent.mesh import dispatch_anomaly


def test_dispatch_anomaly_logs_incident() -> None:
    corr = Correlator()
    ev = AnomalyEvent(
        entity_id="e-smoke",
        signal="sig_a",
        detector="L0",
        severity="WARNING",
        event_time=1.0,
    )
    d = dispatch_anomaly(ev, corr, producer=None)
    assert d is not None
    assert d.actions
    row = get_logged(d.incident_id)
    assert row is not None
    assert row["entity_id"] == "e-smoke"
    assert row["agent_trace"]["turns"]
