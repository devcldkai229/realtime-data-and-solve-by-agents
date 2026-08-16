"""Approval requests via Factory Tool API; escalate after timeout."""

from __future__ import annotations

import logging
import time
from typing import Any

from control.idempotency import make_key

log = logging.getLogger("control.approval")
DEFAULT_TIMEOUT_S = 300.0
_CREATED_AT: dict[str, float] = {}


def _client():
    from fastapi.testclient import TestClient
    from factory_api.main import app

    return TestClient(app)


def create_approval_request(
    action: str,
    rationale: str,
    options: list[dict[str, Any]] | None = None,
    requested_by: str = "AG0_SUPERVISOR",
    idempotency_key: str | None = None,
) -> dict[str, Any]:
    key = idempotency_key or make_key("APPROVAL", action, "REQUEST", "", requested_by)
    r = _client().post(
        "/approvals",
        json={
            "action": action,
            "rationale": rationale,
            "options": options or [],
            "requested_by": requested_by,
        },
        headers={"Idempotency-Key": key},
    )
    data = r.json() if r.content else {}
    if not isinstance(data, dict):
        data = {"body": data}
    aid = str(data.get("id") or "")
    if aid:
        _CREATED_AT[aid] = time.time()
    data["approval_id"] = aid
    data["idempotency_key"] = key
    return data


def decide_approval(approval_id: str, decision: str = "APPROVED", by: str = "shift_manager") -> dict[str, Any]:
    r = _client().post(f"/approvals/{approval_id}/decide", json={"decision": decision, "by": by})
    return r.json() if r.content else {"error": "empty"}


def get_approval(approval_id: str) -> dict[str, Any] | None:
    r = _client().get(f"/approvals/{approval_id}")
    if r.status_code == 404:
        return None
    data = r.json() if r.content else None
    return data if isinstance(data, dict) else None


def escalate_if_timeout(approval_id: str, timeout_s: float = DEFAULT_TIMEOUT_S, now: float | None = None) -> dict[str, Any] | None:
    """If still PENDING after timeout, log escalate. Returns row or None."""
    row = get_approval(approval_id)
    if not row:
        return None
    created = float(row.get("created_at") or _CREATED_AT.get(approval_id) or 0.0)
    ts = now if now is not None else time.time()
    if str(row.get("status") or "").upper() != "PENDING":
        return row
    if ts - created < timeout_s:
        return row
    log.warning("approval %s timed out — escalate", approval_id)
    r = _client().post(
        f"/approvals/{approval_id}/decide",
        json={"decision": "ESCALATED", "by": "system_timeout"},
    )
    data = r.json() if r.content else row
    if isinstance(data, dict):
        data["escalated"] = True
        return data
    return row
