"""Vietnamese display formatting for agent/UI copy. Keep raw floats in JSON fields."""

from __future__ import annotations

from typing import Any


def _to_float(value: Any) -> float | None:
    if value is None:
        return None
    if isinstance(value, dict) and value.get("value") is not None:
        value = value.get("value")
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def fmt_number(value: Any, digits: int = 1, *, keep_frac: bool | None = None) -> str:
    n = _to_float(value)
    if n is None:
        return "—"
    if digits <= 0:
        s = str(int(round(n)))
        frac = ""
    else:
        s = f"{round(n, digits):.{digits}f}"
        frac = s.split(".")[1] if "." in s else ""
    sign = "-" if s.startswith("-") else ""
    s = s.lstrip("-")
    whole = s.split(".")[0]
    groups: list[str] = []
    while whole:
        groups.append(whole[-3:])
        whole = whole[:-3]
    whole_vi = ".".join(reversed(groups)) if groups else "0"
    if digits <= 0:
        return sign + whole_vi
    keep = True if keep_frac is None and digits == 1 else bool(keep_frac)
    if not keep:
        frac = frac.rstrip("0")
        if not frac:
            return sign + whole_vi
    return sign + whole_vi + "," + frac


def fmt_vnd(value: Any) -> str:
    n = _to_float(value)
    if n is None:
        return "—"
    return f"{fmt_number(n, 0)} ₫"


def fmt_ppm(value: Any, digits: int = 1) -> str:
    n = _to_float(value)
    if n is None:
        return "—"
    return f"{fmt_number(n, digits)} ppm"


def fmt_ppm_per_min(value: Any, digits: int = 1) -> str:
    n = _to_float(value)
    if n is None:
        return "—"
    return f"{fmt_number(n, digits)} ppm/phút"
