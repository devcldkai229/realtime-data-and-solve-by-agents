"""Load domain_pack/devices.yaml — metadata, ranges, expected intervals."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from typing import Any

import yaml

# Try common locations for devices.yaml
_candidates = [
    os.environ.get("DEVICES_PATH"),
    "domain_pack/devices.yaml",
    os.path.join(os.path.dirname(__file__), "..", "..", "domain_pack", "devices.yaml"),
]
DEFAULT_PATH = next((p for p in _candidates if p and os.path.isfile(p)), "domain_pack/devices.yaml")


@dataclass(slots=True)
class MetricSpec:
    name: str
    unit: str = ""
    physical_range: tuple[float, float] | None = None
    warn_threshold: float | None = None
    critical_threshold: float | None = None
    bad_direction: str = "high"
    extra: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class DeviceSpec:
    device_code: str
    name_vi: str = ""
    type: str = ""
    criticality: str = "MEDIUM"
    production_line: str = ""
    related_devices: list[str] = field(default_factory=list)
    expected_interval_s: float = 1.0
    metrics: dict[str, MetricSpec] = field(default_factory=dict)


def _metric(name: str, raw: dict[str, Any]) -> MetricSpec:
    rng = raw.get("physical_range")
    lo_hi = None
    if isinstance(rng, (list, tuple)) and len(rng) == 2:
        lo_hi = (float(rng[0]), float(rng[1]))
    known = {
        "unit",
        "physical_range",
        "warn_threshold",
        "critical_threshold",
        "bad_direction",
    }
    extra = {k: v for k, v in raw.items() if k not in known}
    return MetricSpec(
        name=name,
        unit=str(raw.get("unit") or ""),
        physical_range=lo_hi,
        warn_threshold=float(raw["warn_threshold"]) if raw.get("warn_threshold") is not None else None,
        critical_threshold=float(raw["critical_threshold"]) if raw.get("critical_threshold") is not None else None,
        bad_direction=str(raw.get("bad_direction") or "high"),
        extra=extra,
    )


class DeviceRegistry:
    def __init__(self, devices: dict[str, DeviceSpec] | None = None) -> None:
        self.devices = devices or {}

    @classmethod
    def from_path(cls, path: str | None = None) -> DeviceRegistry:
        path = path or DEFAULT_PATH
        if not path or not os.path.isfile(path):
            return cls({})
        with open(path, encoding="utf-8") as f:
            raw = yaml.safe_load(f) or {}
        if not isinstance(raw, dict):
            return cls({})
        devices: dict[str, DeviceSpec] = {}
        for code, spec in raw.items():
            if not isinstance(spec, dict):
                continue
            metrics_raw = spec.get("metrics") or {}
            metrics = {
                str(n): _metric(str(n), v)
                for n, v in metrics_raw.items()
                if isinstance(v, dict)
            }
            devices[str(code)] = DeviceSpec(
                device_code=str(code),
                name_vi=str(spec.get("name_vi") or ""),
                type=str(spec.get("type") or ""),
                criticality=str(spec.get("criticality") or "MEDIUM"),
                production_line=str(spec.get("production_line") or ""),
                related_devices=[str(x) for x in (spec.get("related_devices") or [])],
                expected_interval_s=float(spec.get("expected_interval_s") or 1.0),
                metrics=metrics,
            )
        return cls(devices)

    def get(self, device_code: str) -> DeviceSpec | None:
        return self.devices.get(device_code)

    def expected_interval_s(self, device_code: str, default: float = 1.0) -> float:
        spec = self.devices.get(device_code)
        if spec is None:
            return default
        return spec.expected_interval_s

    def quality_bounds(self) -> dict[str, tuple[float, float]]:
        """Per-device keys `CODE:metric` plus widest per-metric fallback."""
        out: dict[str, tuple[float, float]] = {}
        widest: dict[str, tuple[float, float]] = {}
        for code, spec in self.devices.items():
            for name, m in spec.metrics.items():
                if m.physical_range is None:
                    continue
                out[f"{code}:{name}"] = m.physical_range
                lo, hi = m.physical_range
                prev = widest.get(name)
                if prev is None:
                    widest[name] = (lo, hi)
                else:
                    widest[name] = (min(prev[0], lo), max(prev[1], hi))
        out.update(widest)
        return out
