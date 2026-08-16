"""Thin prometheus_client wrappers named per §9.1."""

from __future__ import annotations

from prometheus_client import Counter, Gauge, Histogram

seal_windows_closed_total = Counter(
    "seal_windows_closed_total", "Windows closed", ["type"]
)
seal_late_events_total = Counter("seal_late_events_total", "Late events side-output")
seal_watermark_idle_advances_total = Counter(
    "seal_watermark_idle_advances_total", "Idle watermark advances"
)
seal_watermark_jumps_rejected_total = Counter(
    "seal_watermark_jumps_rejected_total",
    "Future event_time jumps that did not advance the watermark",
)
seal_e2e_latency_seconds = Histogram(
    "seal_e2e_latency_seconds",
    "now - event_time at emit",
    ["lane"],
    buckets=(0.001, 0.01, 0.05, 0.1, 0.2, 0.5, 1.0, 5.0),
)
seal_kafka_lag = Gauge("seal_kafka_lag", "Consumer lag", ["topic", "partition", "group"])
seal_degradation_mode = Gauge(
    "seal_degradation_mode",
    "0=FULL 1=DEGRADED 2=SURVIVAL",
)
seal_anomalies_total = Counter(
    "seal_anomalies_total", "Fast-lane anomalies", ["severity", "detector"]
)
seal_quality_ratio = Gauge("seal_quality_ratio", "Last closed window quality_ratio")
seal_router_depth_total = Counter("seal_router_depth_total", "Router depth", ["level"])
seal_guardrail_verdicts_total = Counter(
    "seal_guardrail_verdicts_total", "Guardrail verdicts", ["verdict", "rule"]
)
seal_critic_rejections_total = Counter("seal_critic_rejections_total", "AG-3 rejections")
seal_llm_calls_total = Counter(
    "seal_llm_calls_total", "LLM calls", ["agent", "provider", "result"]
)
seal_agent_budget_exceeded_total = Counter(
    "seal_agent_budget_exceeded_total", "Budget trips"
)
tool_authorization_denied = Counter(
    "tool_authorization_denied", "Tool calls blocked by agent allowlist", ["tool", "agent"]
)
