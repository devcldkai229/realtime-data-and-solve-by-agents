"""Factory derived metrics — window functions, load-time test_cases, sanity_range."""

from __future__ import annotations

import math
import os
import re
from dataclasses import dataclass, field
from typing import Any

import yaml
from asteval import Interpreter

_FORBIDDEN = re.compile(r"\b(__import__|import|exec|eval|open|compile)\b")
_DOT_IDENT = re.compile(r"\b([A-Za-z_][A-Za-z0-9_]*\.[A-Za-z_][A-Za-z0-9_]*)\b")
_WINDOW = {"s": 1.0, "m": 60.0, "h": 3600.0}


class DeriveError(ValueError):
    pass


@dataclass
class DerivedResult:
    name: str
    value: float | None
    flags: list[str] = field(default_factory=list)
    unit: str = ""
    extra: dict[str, Any] = field(default_factory=dict)


def parse_window(spec: str | None) -> float | None:
    if not spec:
        return None
    s = str(spec).strip()
    if s.endswith(("s", "m", "h")) and s[:-1].replace(".", "", 1).isdigit():
        return float(s[:-1]) * _WINDOW[s[-1]]
    return None


def _as_list(xs: Any) -> list[float]:
    if xs is None:
        return []
    if isinstance(xs, (list, tuple)):
        return [float(x) for x in xs]
    return [float(xs)]


def _mean(xs: Any, window: Any = None) -> float:
    arr = _as_list(xs)
    return sum(arr) / len(arr) if arr else 0.0


def _std(xs: Any, window: Any = None) -> float:
    arr = _as_list(xs)
    if len(arr) < 2:
        return 0.0
    m = _mean(arr)
    var = sum((x - m) ** 2 for x in arr) / (len(arr) - 1)
    return math.sqrt(var)


def _min(xs: Any, window: Any = None) -> float:
    arr = _as_list(xs)
    return min(arr) if arr else 0.0


def _max(xs: Any, window: Any = None) -> float:
    arr = _as_list(xs)
    return max(arr) if arr else 0.0


def _p95(xs: Any, window: Any = None) -> float:
    arr = sorted(_as_list(xs))
    if not arr:
        return 0.0
    idx = min(len(arr) - 1, max(0, int(math.ceil(0.95 * len(arr)) - 1)))
    return arr[idx]


def _rms(xs: Any, window: Any = None) -> float:
    arr = _as_list(xs)
    if not arr:
        return 0.0
    return math.sqrt(sum(x * x for x in arr) / len(arr))


def _crest_factor(xs: Any, window: Any = None) -> float:
    arr = _as_list(xs)
    r = _rms(arr)
    if r == 0:
        return 0.0
    return max(abs(x) for x in arr) / r


def _times(n: int, dt: float | None) -> list[float]:
    step = float(dt) if dt else 1.0
    return [i * step for i in range(n)]


def _slope(xs: Any, window: Any = None, dt: Any = None) -> float:
    arr = _as_list(xs)
    n = len(arr)
    if n < 2:
        return 0.0
    ts = _times(n, float(dt) if dt is not None else None)
    mx = sum(ts) / n
    my = sum(arr) / n
    num = sum((ts[i] - mx) * (arr[i] - my) for i in range(n))
    den = sum((ts[i] - mx) ** 2 for i in range(n))
    return num / den if den else 0.0


def _r2(xs: Any, window: Any = None, dt: Any = None) -> float:
    arr = _as_list(xs)
    n = len(arr)
    if n < 2:
        return 0.0
    ts = _times(n, float(dt) if dt is not None else None)
    sl = _slope(arr, dt=dt)
    intercept = (sum(arr) / n) - sl * (sum(ts) / n)
    pred = [intercept + sl * t for t in ts]
    my = sum(arr) / n
    ss_tot = sum((y - my) ** 2 for y in arr)
    ss_res = sum((arr[i] - pred[i]) ** 2 for i in range(n))
    return 1.0 - ss_res / ss_tot if ss_tot else 1.0


def _rate_of_change(xs: Any, window: Any = None, dt: Any = None) -> float:
    return _slope(xs, window=window, dt=dt)


def _ewma(xs: Any, window: Any = None, alpha: float = 0.3) -> float:
    arr = _as_list(xs)
    if not arr:
        return 0.0
    y = arr[0]
    a = float(alpha)
    for x in arr[1:]:
        y = a * x + (1 - a) * y
    return y


def _delta(xs: Any, window: Any = None) -> float:
    arr = _as_list(xs)
    if len(arr) < 2:
        return 0.0
    return arr[-1] - arr[0]


def _ratio(a: Any, b: Any) -> float:
    av = float(_as_list(a)[-1] if isinstance(a, (list, tuple)) else a)
    bv = float(_as_list(b)[-1] if isinstance(b, (list, tuple)) else b)
    if bv == 0:
        return 0.0
    return av / bv


def _deviation_pct(xs: Any, setpoint: Any = 0.0, window: Any = None) -> float:
    arr = _as_list(xs)
    if not arr:
        return 0.0
    sp = float(setpoint)
    if sp == 0:
        return 0.0
    return (arr[-1] - sp) / sp * 100.0


def _correlation(a: Any, b: Any, window: Any = None) -> float:
    xa, xb = _as_list(a), _as_list(b)
    n = min(len(xa), len(xb))
    if n < 2:
        return 0.0
    xa, xb = xa[-n:], xb[-n:]
    ma, mb = sum(xa) / n, sum(xb) / n
    num = sum((xa[i] - ma) * (xb[i] - mb) for i in range(n))
    da = math.sqrt(sum((x - ma) ** 2 for x in xa))
    db = math.sqrt(sum((x - mb) ** 2 for x in xb))
    if da == 0 or db == 0:
        return 0.0
    return num / (da * db)


def _clamp(x: Any, lo: Any, hi: Any) -> float:
    v = float(_as_list(x)[-1] if isinstance(x, (list, tuple)) else x)
    return max(float(lo), min(float(hi), v))


FUNCS = {
    "mean": _mean,
    "std": _std,
    "min": _min,
    "max": _max,
    "p95": _p95,
    "slope": _slope,
    "r2": _r2,
    "rms": _rms,
    "crest_factor": _crest_factor,
    "rate_of_change": _rate_of_change,
    "ewma": _ewma,
    "delta": _delta,
    "ratio": _ratio,
    "deviation_pct": _deviation_pct,
    "correlation": _correlation,
    "clamp": _clamp,
    "log": math.log,
    "abs": abs,
    "sqrt": math.sqrt,
}


def _canon_name(name: str) -> str:
    return name.replace(".", "__")


def _rewrite_expr(expr: str) -> str:
    return _DOT_IDENT.sub(lambda m: _canon_name(m.group(1)), expr)


def _eval(expr: str, values: dict[str, Any]) -> float:
    if _FORBIDDEN.search(expr):
        raise DeriveError("forbidden expression")
    rewritten = _rewrite_expr(expr)
    syms: dict[str, Any] = dict(FUNCS)
    for k, v in values.items():
        syms[_canon_name(str(k))] = v
        if "." not in str(k):
            syms[str(k)] = v
    aeval = Interpreter(usersyms=syms, no_print=True)
    out = aeval(rewritten)
    if aeval.error:
        msg = aeval.error[0].get_error() if aeval.error else "expr failed"
        raise DeriveError(str(msg))
    return float(out)


def _iso_zone(rms: float, zones: dict[str, Any]) -> str:
    a = float(zones.get("A", 1.4))
    b = float(zones.get("B", 2.8))
    c = float(zones.get("C", 4.5))
    if rms < a:
        return "A"
    if rms < b:
        return "B"
    if rms < c:
        return "C"
    return "D"


class DeriveEngine:
    def __init__(self, specs: dict[str, dict[str, Any]] | None = None) -> None:
        self.specs = specs or {}
        self._validate()

    @classmethod
    def load(cls, path: str) -> DeriveEngine:
        if not path or not os.path.isfile(path):
            return cls({})
        with open(path, encoding="utf-8") as f:
            raw = yaml.safe_load(f) or {}
        if not isinstance(raw, dict):
            return cls({})
        if isinstance(raw.get("derived"), dict):
            raw = raw["derived"]
        specs = {str(k): v for k, v in raw.items() if isinstance(v, dict) and v.get("expr")}
        return cls(specs)

    def _validate(self) -> None:
        for name, spec in self.specs.items():
            cases = spec.get("test_cases") or []
            if len(cases) < 2:
                raise DeriveError(f"{name}: need >= 2 test_cases")
            if not spec.get("sanity_range"):
                raise DeriveError(f"{name}: sanity_range required")
            for tc in cases:
                ins = dict(tc.get("in") or {})
                expected = float(tc["out"])
                tol = float(tc.get("tol") or 0.0)
                got = _eval(str(spec["expr"]), ins)
                if abs(got - expected) > tol:
                    raise DeriveError(
                        f"CÔNG THỨC SAI: {name}({ins}) = {got}, kỳ vọng {expected} ± {tol}"
                    )

    def compute(self, name: str, values: dict[str, Any]) -> DerivedResult:
        spec = self.specs.get(name)
        if spec is None:
            raise DeriveError(f"unknown derived: {name}")
        flags: list[str] = []
        extra: dict[str, Any] = {}
        try:
            got = _eval(str(spec["expr"]), values)
        except (DeriveError, TypeError, ValueError):
            return DerivedResult(name=name, value=None, flags=["DERIVE_FAILED"], unit=str(spec.get("unit") or ""))
        rng = spec.get("sanity_range")
        if isinstance(rng, (list, tuple)) and len(rng) == 2:
            lo, hi = float(rng[0]), float(rng[1])
            if not (lo <= got <= hi):
                flags.append("DERIVED_OUT_OF_RANGE")
                return DerivedResult(name=name, value=got, flags=flags, unit=str(spec.get("unit") or ""))
        zones = spec.get("iso_zones")
        if isinstance(zones, dict):
            extra["iso_zone"] = _iso_zone(got, zones)
        return DerivedResult(name=name, value=got, flags=flags, unit=str(spec.get("unit") or ""), extra=extra)

    def compute_all(self, store: Any, now: float | None = None) -> dict[str, dict[str, DerivedResult]]:
        """Recompute every spec from HotStore series/state. Skip out-of-range writes."""
        by_device: dict[str, dict[str, DerivedResult]] = {}
        for name, spec in self.specs.items():
            values = self._gather(spec, store, now)
            if values is None:
                continue
            result = self.compute(name, values)
            device = str(spec.get("device") or "CROSS")
            by_device.setdefault(device, {})[name] = result
            if "DERIVED_OUT_OF_RANGE" in result.flags or result.value is None:
                continue
            payload = {"value": result.value, "unit": result.unit, "flags": result.flags, **result.extra}
            existing = store.get_derived(device)
            existing[name] = payload
            store.set_derived(device, existing)
        return by_device

    def _gather(self, spec: dict[str, Any], store: Any, now: float | None) -> dict[str, Any] | None:
        requires = [str(x) for x in (spec.get("requires") or [])]
        win_s = parse_window(spec.get("window")) or 300.0
        t1 = float(now or 0.0)
        t0 = t1 - win_s if t1 else 0.0
        values: dict[str, Any] = {}
        for req in requires:
            if "." in req:
                code, metric = req.split(".", 1)
            else:
                code = str(spec.get("device") or "")
                metric = req
            if not code:
                return None
            if t1:
                pts = store.get_series(code, metric, t0, t1)
                if pts:
                    values[req] = [p[1] for p in pts]
                    if "dt" not in values and len(pts) >= 2:
                        gaps = [pts[i][0] - pts[i - 1][0] for i in range(1, len(pts)) if pts[i][0] > pts[i - 1][0]]
                        if gaps:
                            values["dt"] = sorted(gaps)[len(gaps) // 2]
                    continue
            st = store.get_state(code)
            m = (st.get("metrics") or {}).get(metric)
            if m is None:
                return None
            values[req] = float(m)
        expr = str(spec.get("expr") or "")
        if not any(fn in expr for fn in ("rms(", "slope(", "correlation(", "mean(", "std(", "p95(")):
            for k, v in list(values.items()):
                if isinstance(v, list) and v:
                    values[k] = float(v[-1])
        return values
