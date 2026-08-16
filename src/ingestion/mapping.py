"""Mapping DSL: any inbound JSON → Record (§4.2)."""

from __future__ import annotations

import logging
import os
import re
from datetime import datetime, timezone
from typing import Any
from zoneinfo import ZoneInfo

import jmespath
import yaml
from asteval import Interpreter

from common.contracts import Quality, Record
from ingestion.quality_gate import sanitize_event_time

log = logging.getLogger(__name__)

_EPOCH_S = (1.0e9, 2.0e9)
_EPOCH_MS = (1.0e12, 2.0e12)
_EPOCH_US = (1.0e15, 2.0e15)


def _jmes(path: str | None, data: Any) -> Any:
    if not path:
        return None
    p = path.strip()
    if p.startswith("$."):
        p = p[2:]
    elif p.startswith("$"):
        p = p[1:].lstrip(".")
    try:
        return jmespath.search(p, data)
    except Exception:
        return None


def _leaves(obj: Any, prefix: str = "") -> dict[str, Any]:
    out: dict[str, Any] = {}
    if isinstance(obj, dict):
        for k, v in obj.items():
            path = f"{prefix}.{k}" if prefix else k
            if isinstance(v, (dict, list)):
                out.update(_leaves(v, path))
            else:
                out[path] = v
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            path = f"{prefix}[{i}]"
            if isinstance(v, (dict, list)):
                out.update(_leaves(v, path))
            else:
                out[path] = v
    return out


def _mapped_paths(spec: dict[str, Any]) -> set[str]:
    paths: set[str] = set()

    def add(from_expr: Any) -> None:
        if isinstance(from_expr, str) and from_expr.startswith("$"):
            p = from_expr[2:] if from_expr.startswith("$.") else from_expr[1:].lstrip(".")
            paths.add(p)

    for key in ("entity_id", "event_time", "seq", "entity_type", "site"):
        node = spec.get(key)
        if isinstance(node, dict):
            add(node.get("from"))
        elif isinstance(node, str):
            add(node)
    for _name, node in (spec.get("signals") or {}).items():
        if isinstance(node, dict):
            add(node.get("from"))
        elif isinstance(node, str):
            add(node)
    return paths


def parse_event_time(
    value: Any,
    *,
    fmt: str = "auto",
    assume_tz: str = "UTC",
    strptime_pattern: str | None = None,
) -> float | None:
    """Seven formats: epoch s/ms/us, ISO Z, ISO offset, naive+assume_tz, strptime."""
    if value is None:
        return None
    fmt = (fmt or "auto").lower()
    if fmt == "strptime" and strptime_pattern and isinstance(value, str):
        dt = datetime.strptime(value, strptime_pattern)
        tz = ZoneInfo(assume_tz) if assume_tz else timezone.utc
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=tz)
        return dt.timestamp()

    if isinstance(value, (int, float)) and not isinstance(value, bool):
        x = float(value)
        if fmt in ("epoch_s", "s") or (fmt == "auto" and _EPOCH_S[0] <= x <= _EPOCH_S[1]):
            return x
        if fmt in ("epoch_ms", "ms") or (fmt == "auto" and _EPOCH_MS[0] <= x <= _EPOCH_MS[1]):
            return x / 1e3
        if fmt in ("epoch_us", "us") or (fmt == "auto" and _EPOCH_US[0] <= x <= _EPOCH_US[1]):
            return x / 1e6
        if fmt == "auto" and 0 < x < 1e11:
            return x
        return x

    if isinstance(value, str):
        if fmt in ("auto", "iso8601", "rfc3339"):
            s = value.strip()
            if s.endswith("Z"):
                s = s[:-1] + "+00:00"
            try:
                dt = datetime.fromisoformat(s)
            except ValueError:
                dt = None
            if dt is not None:
                if dt.tzinfo is None:
                    dt = dt.replace(tzinfo=ZoneInfo(assume_tz) if assume_tz else timezone.utc)
                return dt.timestamp()
        if strptime_pattern:
            return parse_event_time(
                value, fmt="strptime", assume_tz=assume_tz, strptime_pattern=strptime_pattern
            )
    return None


def _transform(expr: str | None, x: Any) -> Any:
    if not expr or x is None:
        return x
    if re.search(r"\b(__import__|import|exec|eval|open|compile)\b", expr):
        raise ValueError("forbidden transform")
    aeval = Interpreter(usersyms={"x": float(x)}, no_print=True)
    out = aeval(expr)
    if aeval.error:
        raise ValueError(aeval.error[0].get_error() if aeval.error else "transform failed")
    return float(out)


def _fallback_value(fb: Any, payload: dict, source_meta: dict, ingestion_ts: float) -> tuple[Any, bool]:
    if fb is None:
        return None, False
    if isinstance(fb, list):
        for item in fb:
            val, used = _fallback_value(item, payload, source_meta, ingestion_ts)
            if val is not None and val != "":
                return val, used
        return None, False
    if fb == "ingestion_ts":
        return ingestion_ts, True
    if isinstance(fb, str) and ("src_topic" in fb or "split" in fb or fb == "topic_tail"):
        topic = str(source_meta.get("src_topic") or source_meta.get("mqtt_topic") or "")
        return topic.rstrip("/").split("/")[-1] if topic else None, True
    got = _jmes(fb, payload) if isinstance(fb, str) else None
    return got, False


def _extract_with_fallback(node: Any, payload: dict, source_meta: dict, ingestion_ts: float) -> tuple[Any, bool]:
    """Return (value, used_fallback)."""
    if node is None:
        return None, False
    if isinstance(node, str):
        return _jmes(node, payload), False
    frm = node.get("from")
    val = _jmes(frm, payload) if frm else None
    if val is not None and val != "":
        return val, False
    return _fallback_value(node.get("fallback"), payload, source_meta, ingestion_ts)


def expand_payloads(payload: dict[str, Any]) -> list[dict[str, Any]]:
    """BTC factory envelope is one JSON with devices[]; weather is a single object."""
    devices = payload.get("devices")
    if isinstance(devices, list) and devices and all(isinstance(d, dict) for d in devices):
        shared = {k: v for k, v in payload.items() if k != "devices"}
        rows: list[dict[str, Any]] = []
        for d in devices:
            row = dict(shared)
            row.update(d)
            code = d.get("deviceCode") or d.get("device_code") or d.get("device_id")
            if code and not row.get("device_code"):
                row["device_code"] = code
            metrics = d.get("metrics")
            if isinstance(metrics, dict):
                data = dict(row.get("data") or {})
                data.update(metrics)
                row["data"] = data
            rows.append(row)
        return rows
    row = dict(payload)
    telem = row.get("telemetry")
    if isinstance(telem, dict):
        data = dict(row.get("data") or {})
        data.update(telem)
        row["data"] = data
    if row.get("device_id") and not row.get("device_code"):
        row["device_code"] = row["device_id"]
    return [row]


class MappingEngine:
    def __init__(self, spec: dict[str, Any]) -> None:
        self.spec = spec

    @classmethod
    def from_yaml(cls, path: str) -> MappingEngine:
        with open(path, encoding="utf-8") as f:
            return cls(yaml.safe_load(f) or {})

    def apply(
        self,
        payload: dict[str, Any],
        *,
        ingestion_ts: float,
        source_meta: dict[str, Any] | None = None,
    ) -> Record:
        meta = source_meta or {}
        flags: list[str] = []
        entity_id, _ = _extract_with_fallback(self.spec.get("entity_id"), payload, meta, ingestion_ts)
        entity_id = "" if entity_id is None else str(entity_id)

        et_node = self.spec.get("event_time") or {}
        raw_et, used_fb = _extract_with_fallback(et_node, payload, meta, ingestion_ts)
        fmt = "auto"
        assume_tz = "UTC"
        pattern = None
        if isinstance(et_node, dict):
            fmt = et_node.get("format") or et_node.get("unit") or "auto"
            if fmt in ("s", "ms", "us"):
                fmt = {"s": "epoch_s", "ms": "epoch_ms", "us": "epoch_us"}[fmt]
            assume_tz = et_node.get("assume_tz") or "UTC"
            pattern = et_node.get("strptime")
        event_time = parse_event_time(raw_et, fmt=fmt, assume_tz=assume_tz, strptime_pattern=pattern)
        if used_fb or event_time is None:
            if event_time is None:
                event_time = ingestion_ts
                flags.append("NO_EVENT_TIME")
            elif used_fb:
                flags.append("NO_EVENT_TIME")
        event_time, et_flags = sanitize_event_time(float(event_time or 0.0), float(ingestion_ts))
        flags.extend(et_flags)

        signals: dict[str, float] = {}
        for name, node in (self.spec.get("signals") or {}).items():
            val, _ = _extract_with_fallback(node, payload, meta, ingestion_ts)
            if isinstance(node, dict) and node.get("transform") and val is not None:
                val = _transform(node["transform"], val)
            if val is None:
                continue
            try:
                signals[name] = float(val)
            except (TypeError, ValueError):
                continue

        seq_val, _ = _extract_with_fallback(self.spec.get("seq") or {"from": "$.seq"}, payload, meta, ingestion_ts)
        seq = None
        if seq_val is not None:
            try:
                seq = int(seq_val)
            except (TypeError, ValueError):
                seq = None

        entity_type, _ = _extract_with_fallback(self.spec.get("entity_type"), payload, meta, ingestion_ts)
        site, _ = _extract_with_fallback(self.spec.get("site"), payload, meta, ingestion_ts)

        mapped = _mapped_paths(self.spec)
        extra: dict[str, Any] = {}
        if self.spec.get("raw_extra") == "*":
            for path, val in _leaves(payload).items():
                if path not in mapped:
                    extra[path] = val

        return Record(
            entity_id=entity_id,
            entity_type=str(entity_type or ""),
            site=str(site or ""),
            event_time=float(event_time or 0.0),
            ingestion_ts=float(ingestion_ts),
            seq=seq,
            signals=signals,
            quality=Quality(valid=True, flags=flags, clock_skew_s=0.0),
            raw_extra=extra,
            meta=dict(meta),
        )


class MappingLoader:
    """Hot-reload mapping.yaml when mtime or .mapping_rev changes."""

    def __init__(self, path: str) -> None:
        self.path = path
        self.rev_path = os.path.join(os.path.dirname(path) or ".", ".mapping_rev")
        self._mtime = 0.0
        self._rev = ""
        self.engine = MappingEngine({})
        self.reload()

    def reload(self) -> bool:
        try:
            mtime = os.path.getmtime(self.path)
        except OSError:
            return False
        rev = ""
        try:
            rev = open(self.rev_path, encoding="utf-8").read()
        except OSError as e:
            log.debug("mapping rev missing: %s", e)
        if mtime == self._mtime and rev == self._rev and self.engine.spec:
            return False
        self.engine = MappingEngine.from_yaml(self.path)
        self._mtime = mtime
        self._rev = rev
        return True
