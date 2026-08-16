"""YAML-declared derived signals with load-time test_cases and runtime sanity."""

from __future__ import annotations

import logging
import os
import re
from typing import Any

import yaml
from asteval import Interpreter

from common.contracts import Record

log = logging.getLogger(__name__)

_FORBIDDEN = re.compile(r"\b(__import__|import|exec|eval|open|compile)\b")


class DerivedError(ValueError):
    pass


def _eval_expr(expr: str, values: dict[str, float]) -> float:
    if _FORBIDDEN.search(expr):
        raise DerivedError("forbidden expression")
    aeval = Interpreter(usersyms={k: float(v) for k, v in values.items()}, no_print=True)
    out = aeval(expr)
    if aeval.error:
        msg = aeval.error[0].get_error() if aeval.error else "expr failed"
        raise DerivedError(str(msg))
    return float(out)


class DerivedRegistry:
    def __init__(self, specs: dict[str, dict[str, Any]] | None = None) -> None:
        self.specs = specs or {}
        self._validate()

    @classmethod
    def from_path(cls, path: str) -> DerivedRegistry:
        if not path or not os.path.isfile(path):
            return cls({})
        with open(path, encoding="utf-8") as f:
            raw = yaml.safe_load(f) or {}
        if not isinstance(raw, dict):
            return cls({})
        if isinstance(raw.get("derived"), dict):
            raw = raw["derived"]
        specs = {
            str(k): v
            for k, v in raw.items()
            if isinstance(v, dict) and v.get("expr")
        }
        return cls(specs)

    def _validate(self) -> None:
        for name, spec in self.specs.items():
            for tc in spec.get("test_cases") or []:
                ins = {str(k): float(v) for k, v in (tc.get("in") or {}).items()}
                expected = float(tc["out"])
                tol = float(tc.get("tol") or 0.0)
                got = _eval_expr(str(spec["expr"]), ins)
                if abs(got - expected) > tol:
                    raise DerivedError(
                        f"CÔNG THỨC SAI: {name}({ins}) = {got}, kỳ vọng {expected} ± {tol}"
                    )

    def apply(self, rec: Record) -> Record:
        if not self.specs:
            return rec
        flags = list(rec.quality.flags)
        for name, spec in self.specs.items():
            requires = [str(x) for x in (spec.get("requires") or [])]
            if any(r not in rec.signals for r in requires):
                continue
            vals = {r: float(rec.signals[r]) for r in requires}
            try:
                got = _eval_expr(str(spec["expr"]), vals)
            except (DerivedError, TypeError, ValueError) as e:
                log.debug("derived %s skipped: %s", name, e)
                continue
            rng = spec.get("sanity_range")
            if isinstance(rng, (list, tuple)) and len(rng) == 2:
                lo, hi = float(rng[0]), float(rng[1])
                if not (lo <= got <= hi):
                    flags.append("DERIVED_OUT_OF_RANGE")
                    continue
            rec.signals[name] = got
        rec.quality.flags = list(dict.fromkeys(flags))
        if "DERIVED_OUT_OF_RANGE" in rec.quality.flags:
            rec.quality.valid = False
        return rec
