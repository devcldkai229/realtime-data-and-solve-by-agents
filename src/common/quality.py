"""Single source of truth for 'is this record usable for decisions?'."""

from __future__ import annotations

from typing import Any

BLOCKING_FLAGS = frozenset(
    {
        "OUT_OF_RANGE",
        "STUCK_AT",
        "IMPOSSIBLE_RATE",
        "EVENT_TIME_IN_FUTURE",
    }
)


def is_trusted(rec: Any) -> bool:
    """NGUỒN SỰ THẬT DUY NHẤT cho câu hỏi 'dùng được không'."""
    quality = getattr(rec, "quality", None)
    if quality is None:
        flags = list(rec.get("quality", {}).get("flags") or []) if isinstance(rec, dict) else []
        valid = bool(rec.get("quality", {}).get("valid", True)) if isinstance(rec, dict) else False
        return valid and not (set(flags) & BLOCKING_FLAGS)
    flags = list(getattr(quality, "flags", None) or [])
    if set(flags) & BLOCKING_FLAGS:
        return False
    return bool(getattr(quality, "valid", True))
