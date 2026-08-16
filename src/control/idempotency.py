"""Deterministic idempotency keys from intent — never from timestamp."""

from __future__ import annotations

import hashlib

from store.hot_store import get_hot_store


def make_key(
    intent: str,
    device: str,
    task_type: str,
    shift_id: str = "",
    requester: str = "ag5",
) -> str:
    raw = f"{intent}|{device}|{task_type}|{shift_id}|{requester}"
    return "idem_" + hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]


def remember(key: str, resource_id: str) -> str:
    return get_hot_store().put_idem(key, resource_id)


def lookup(key: str) -> str | None:
    return get_hot_store().get_idem(key)
