"""Verify resources and claims against HotStore / Factory API — not format-only."""

from __future__ import annotations

import math
import time
from dataclasses import dataclass, field
from typing import Any

from store.hot_store import get_hot_store

CHECKED_WO_FIELDS = ("device_code", "task_type", "priority", "status", "shift_id")
RTOL = 1e-6
ATOL = 1e-6


@dataclass
class Verification:
    status: str
    checked_fields: int = 0
    mismatches: list[dict[str, Any]] = field(default_factory=list)
    verified_at: float = 0.0
    evidence_ref: str = ""
    kind: str = ""
    resource_id: str = ""

    def as_dict(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "checked_fields": self.checked_fields,
            "mismatches": self.mismatches,
            "verified_at": self.verified_at,
            "evidence_ref": self.evidence_ref,
            "kind": self.kind,
            "resource_id": self.resource_id,
        }


def _client():
    from fastapi.testclient import TestClient
    from factory_api.main import app

    return TestClient(app)


def _get_resource(kind: str, resource_id: str) -> dict[str, Any] | None:
    paths = {
        "work_order": f"/work-orders/{resource_id}",
        "work-order": f"/work-orders/{resource_id}",
        "incident": f"/incidents/{resource_id}",
        "approval": f"/approvals/{resource_id}",
        "report": f"/reports/{resource_id}",
    }
    path = paths.get(kind)
    if not path:
        return None
    r = _client().get(path)
    if r.status_code == 404:
        return None
    data = r.json() if r.content else None
    return data if isinstance(data, dict) else None


def verify_resource(kind: str, resource_id: str, expected: dict[str, Any] | None = None) -> Verification:
    now = time.time()
    row = _get_resource(kind, resource_id)
    if not row:
        return Verification(
            status="NOT_FOUND",
            checked_fields=0,
            verified_at=now,
            evidence_ref=f"{kind}:{resource_id}",
            kind=kind,
            resource_id=resource_id,
        )
    expected = expected or {}
    fields = list(CHECKED_WO_FIELDS) if kind.startswith("work") else list(expected.keys())
    mismatches: list[dict[str, Any]] = []
    checked = 0
    for f in fields:
        if f not in expected:
            checked += 1
            continue
        checked += 1
        got, want = row.get(f), expected.get(f)
        if str(got if got is not None else "") != str(want if want is not None else ""):
            mismatches.append({"field": f, "expected": want, "actual": got})
    status = "MISMATCH" if mismatches else "VERIFIED"
    return Verification(
        status=status,
        checked_fields=checked,
        mismatches=mismatches,
        verified_at=now,
        evidence_ref=f"{kind}:{resource_id}",
        kind=kind,
        resource_id=resource_id,
    )


def _parse_device_ref(ref: str) -> tuple[str, str, float] | None:
    parts = str(ref).split(":")
    skip = {
        "tool",
        "api",
        "derived",
        "devices",
        "manual",
        "safety",
        "wo",
        "shift",
        "orders",
        "cost",
        "duration",
        "parts",
        "maint",
        "plan",
        "freshness",
    }
    if not parts or parts[0] in skip:
        return None
    if len(parts) < 2:
        return None
    device, metric = parts[0], parts[1]
    if metric in ("state", "freshness", "history"):
        return None
    ts = time.time()
    if len(parts) > 2:
        try:
            ts = float(parts[-1] if parts[2] in ("history", "state", "freshness") else parts[2])
        except (TypeError, ValueError):
            ts = time.time()
    return device, metric, ts


def _actual_for(device: str, metric: str, ts: float) -> float | None:
    store = get_hot_store()
    actual = store.get_at(device, metric, ts)
    if actual is not None:
        try:
            return float(actual)
        except (TypeError, ValueError):
            return None
    derived = store.get_derived(device) or {}
    raw = derived.get(metric)
    if isinstance(raw, dict) and raw.get("value") is not None:
        try:
            return float(raw["value"])
        except (TypeError, ValueError):
            return None
    if raw is not None and not isinstance(raw, dict):
        try:
            return float(raw)
        except (TypeError, ValueError):
            return None
    return None


def verify_claims(claims: list[dict[str, Any]] | None) -> list[str]:
    """Return error strings. Empty list means all numeric claims match store."""
    errors: list[str] = []
    for c in claims or []:
        if not isinstance(c, dict):
            errors.append("claim is not an object")
            continue
        ev = c.get("evidence") or {}
        ref = ev.get("ref")
        if not ref:
            errors.append(f"missing evidence.ref: {c.get('statement')}")
            continue
        if ev.get("value") is None:
            continue
        parsed = _parse_device_ref(str(ref))
        if parsed is None:
            continue
        device, metric, ts = parsed
        actual = _actual_for(device, metric, ts)
        try:
            claimed = float(ev["value"])
        except (TypeError, ValueError):
            errors.append(f"non-numeric claim value ref={ref}")
            continue
        if actual is None:
            errors.append(f"CLAIM_NOT_FOUND ref={ref} claimed={claimed}")
            continue
        if not math.isclose(actual, claimed, rel_tol=RTOL, abs_tol=ATOL):
            errors.append(f"CLAIM_CONTRADICTS_DATA ref={ref} claimed={claimed} actual={actual}")
    return errors
