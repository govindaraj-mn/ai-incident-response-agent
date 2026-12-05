"""Prometheus metrics for observability."""
from __future__ import annotations

from prometheus_client import CONTENT_TYPE_LATEST, Counter, Histogram, generate_latest

INVESTIGATIONS = Counter("incident_investigations_total", "Investigations by status", ["status"])
INVESTIGATION_DURATION = Histogram("incident_investigation_duration_seconds", "Investigation duration")
TOOL_CALLS = Counter("incident_tool_calls_total", "Tool calls by tool and outcome", ["tool", "outcome"])
TOOL_LATENCY = Histogram("incident_tool_latency_seconds", "Tool latency", ["tool"])
LLM_REQUESTS = Counter("incident_llm_requests_total", "LLM requests", ["task", "provider"])
LLM_LATENCY = Histogram("incident_llm_latency_seconds", "LLM latency", ["task"])
RAG_RETRIEVALS = Counter("incident_rag_retrievals_total", "RAG retrievals")
AGENT_FAILURES = Counter("incident_agent_failures_total", "Agent failures", ["stage"])


def observe_investigation(status: str, duration_s: float) -> None:
    INVESTIGATIONS.labels(status=status).inc()
    INVESTIGATION_DURATION.observe(max(0.0, duration_s))


def observe_tool(tool: str, ok: bool, latency_s: float) -> None:
    TOOL_CALLS.labels(tool=tool, outcome="ok" if ok else "error").inc()
    TOOL_LATENCY.labels(tool=tool).observe(max(0.0, latency_s))


def observe_llm(task: str, provider: str, latency_ms: int, in_tok: int = 0, out_tok: int = 0) -> None:
    LLM_REQUESTS.labels(task=task, provider=provider).inc()
    LLM_LATENCY.labels(task=task).observe(max(0.0, latency_ms / 1000.0))


def observe_rag(n: int) -> None:
    RAG_RETRIEVALS.inc()


def observe_failure(stage: str) -> None:
    AGENT_FAILURES.labels(stage=stage).inc()


def metrics_payload() -> tuple[bytes, str]:
    return generate_latest(), CONTENT_TYPE_LATEST
