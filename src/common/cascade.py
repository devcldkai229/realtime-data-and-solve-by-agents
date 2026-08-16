"""Cascade failure detection — propagate OFFLINE/STALE through related_devices chain."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from common.devices import DeviceRegistry

# Define upstream dependencies (output of A is input of B)
# Format: B depends on A (A failure affects B)
DEPENDENCY_GRAPH: dict[str, list[str]] = {
    "MOTOR_01": ["LINE_01"],           # Motor depends on power line
    "CONVEYOR_01": ["MOTOR_01"],       # Conveyor depends on motor
    "PRESS_01": ["CONVEYOR_01"],       # Press depends on conveyor feeding
    "PROBE_01": ["PRESS_01"],          # Probe monitors press output
    "GAS_01": ["PRESS_01"],            # Gas sensor monitors press emissions
}


@dataclass
class CascadeResult:
    device_code: str
    own_level: str
    effective_level: str
    upstream_issues: list[str]
    is_degraded: bool

    def to_dict(self) -> dict[str, Any]:
        return {
            "device_code": self.device_code,
            "own_level": self.own_level,
            "effective_level": self.effective_level,
            "upstream_issues": self.upstream_issues,
            "is_degraded": self.is_degraded,
        }


def get_upstream_chain(device_code: str, visited: set[str] | None = None) -> list[str]:
    """Get all upstream dependencies recursively."""
    visited = visited or set()
    if device_code in visited:
        return []
    visited.add(device_code)
    
    direct = DEPENDENCY_GRAPH.get(device_code, [])
    chain = list(direct)
    for dep in direct:
        chain.extend(get_upstream_chain(dep, visited))
    return chain


def get_downstream_chain(device_code: str) -> list[str]:
    """Get all devices that depend on this device."""
    downstream: list[str] = []
    for dev, deps in DEPENDENCY_GRAPH.items():
        if device_code in deps:
            downstream.append(dev)
            downstream.extend(get_downstream_chain(dev))
    return downstream


def analyze_cascade(
    device_states: dict[str, dict[str, Any]],
    registry: DeviceRegistry | None = None,
) -> dict[str, CascadeResult]:
    """
    Analyze all devices and propagate upstream failures.
    
    Returns effective freshness considering cascade effects.
    """
    results: dict[str, CascadeResult] = {}
    
    def get_level(code: str) -> str:
        st = device_states.get(code, {})
        fr = st.get("freshness") or {}
        return str(fr.get("level") or "OFFLINE")
    
    for device_code in device_states:
        own_level = get_level(device_code)
        upstream_chain = get_upstream_chain(device_code)
        upstream_issues: list[str] = []
        
        # Check upstream devices
        for upstream in upstream_chain:
            up_level = get_level(upstream)
            if up_level in ("OFFLINE", "STALE"):
                upstream_issues.append(f"{upstream}:{up_level}")
        
        # Determine effective level
        if upstream_issues:
            # If any upstream is OFFLINE, this device's data is unreliable
            if any("OFFLINE" in issue for issue in upstream_issues):
                effective_level = "DEGRADED_UPSTREAM_OFFLINE"
            else:
                effective_level = "DEGRADED_UPSTREAM_STALE"
            is_degraded = True
        else:
            effective_level = own_level
            is_degraded = False
        
        results[device_code] = CascadeResult(
            device_code=device_code,
            own_level=own_level,
            effective_level=effective_level,
            upstream_issues=upstream_issues,
            is_degraded=is_degraded,
        )
    
    return results


def impact_analysis(failed_device: str) -> dict[str, Any]:
    """
    Given a failed device, analyze impact on the production chain.
    
    Returns:
        - affected_devices: list of downstream devices
        - severity: how critical is this failure
        - recommended_actions: what to do
    """
    downstream = get_downstream_chain(failed_device)
    upstream = get_upstream_chain(failed_device)
    
    # Calculate severity based on position in chain and criticality
    if failed_device == "LINE_01":
        severity = "CRITICAL"
        impact = "Entire production line loses power"
    elif failed_device == "MOTOR_01":
        severity = "HIGH"
        impact = "Conveyor stops, downstream processes starved"
    elif failed_device == "CONVEYOR_01":
        severity = "HIGH"
        impact = "Material flow interrupted to press"
    elif failed_device in ("PRESS_01", "PROBE_01", "GAS_01"):
        severity = "MEDIUM"
        impact = "Process monitoring degraded"
    else:
        severity = "LOW"
        impact = "Limited impact"
    
    actions: list[str] = []
    if downstream:
        actions.append(f"Monitor downstream devices: {', '.join(downstream)}")
    if upstream:
        actions.append(f"Check upstream chain: {', '.join(upstream)}")
    actions.append("Investigate root cause before trusting downstream data")
    
    return {
        "failed_device": failed_device,
        "affected_downstream": downstream,
        "upstream_dependencies": upstream,
        "severity": severity,
        "impact_summary": impact,
        "recommended_actions": actions,
    }


def detect_anomalies(device_states: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    """
    Detect suspicious patterns in the device chain.
    
    Examples:
    - MOTOR_01 OFFLINE but CONVEYOR_01 still FRESH = anomaly
    - LINE_01 OFFLINE but MOTOR_01 still reporting current = sensor error
    """
    anomalies: list[dict[str, Any]] = []
    
    def get_level(code: str) -> str:
        st = device_states.get(code, {})
        fr = st.get("freshness") or {}
        return str(fr.get("level") or "OFFLINE")
    
    def has_metrics(code: str) -> bool:
        st = device_states.get(code, {})
        return bool(st.get("metrics"))
    
    # Check: upstream OFFLINE but downstream reporting
    for downstream, upstreams in DEPENDENCY_GRAPH.items():
        down_level = get_level(downstream)
        down_has_data = has_metrics(downstream)
        
        for upstream in upstreams:
            up_level = get_level(upstream)
            
            if up_level == "OFFLINE" and down_level in ("FRESH", "AGING") and down_has_data:
                anomalies.append({
                    "type": "IMPOSSIBLE_STATE",
                    "description": f"{downstream} reporting FRESH but upstream {upstream} is OFFLINE",
                    "affected": [upstream, downstream],
                    "severity": "WARNING",
                    "possible_causes": [
                        f"{downstream} sensor malfunction (reporting stale cached data)",
                        f"{upstream} sensor failure (device actually working)",
                        "Timestamp sync issue",
                    ],
                    "action": f"Verify physical state of {upstream} and {downstream}",
                })
    
    # Check: sudden gap in chain (one device OFFLINE in middle)
    chain_order = ["LINE_01", "MOTOR_01", "CONVEYOR_01", "PRESS_01", "PROBE_01"]
    levels = [get_level(c) for c in chain_order]
    
    for i in range(1, len(levels) - 1):
        if levels[i] == "OFFLINE" and levels[i-1] != "OFFLINE" and levels[i+1] != "OFFLINE":
            anomalies.append({
                "type": "CHAIN_GAP",
                "description": f"{chain_order[i]} OFFLINE but neighbors are online",
                "affected": [chain_order[i-1], chain_order[i], chain_order[i+1]],
                "severity": "INFO",
                "possible_causes": [
                    f"{chain_order[i]} sensor/connection failure",
                    "Network partition",
                ],
                "action": f"Check {chain_order[i]} connectivity",
            })
    
    return anomalies
