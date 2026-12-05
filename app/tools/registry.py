"""Tool registry: diagnostic (read-only) + remediation (mutating) tools.

All tools read from the deterministic Simulator in simulation mode.
Inputs validated; outputs structured; mutating tools require approval flag
checked by the workflow/API layer before execution.
"""
from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any, Callable, Dict, List

from ..simulator.scenarios import Simulator

DIAGNOSTIC_TOOLS = {
    "get_service_health",
    "get_metrics",
    "get_logs",
    "get_recent_errors",
    "get_infra_status",
    "get_k8s_status",
    "get_deployment_info",
    "search_runbooks",
}

MUTATING_TOOLS = {
    "restart_service",
    "rollback_deployment",
    "scale_workload",
    "run_recovery_procedure",
}

ALLOWED_REMEDIATIONS = MUTATING_TOOLS


@dataclass
class ToolSpec:
    name: str
    description: str
    mutating: bool
    requires_approval: bool


TOOL_SPECS: Dict[str, ToolSpec] = {
    "get_service_health": ToolSpec("get_service_health", "Retrieve application health status.", False, False),
    "get_metrics": ToolSpec("get_metrics", "Retrieve monitoring metrics (cpu, memory, errors, latency).", False, False),
    "get_logs": ToolSpec("get_logs", "Read recent application logs.", False, False),
    "get_recent_errors": ToolSpec("get_recent_errors", "Retrieve recent error events.", False, False),
    "get_infra_status": ToolSpec("get_infra_status", "Query infrastructure status incl. DB connectivity.", False, False),
    "get_k8s_status": ToolSpec("get_k8s_status", "Inspect Kubernetes workloads/pods.", False, False),
    "get_deployment_info": ToolSpec("get_deployment_info", "Read deployment info and rollout status.", False, False),
    "search_runbooks": ToolSpec("search_runbooks", "Search operational runbooks (RAG).", False, False),
    "restart_service": ToolSpec("restart_service", "Restart an unhealthy application (simulated).", True, True),
    "rollback_deployment": ToolSpec("rollback_deployment", "Roll back a failed deployment (simulated).", True, True),
    "scale_workload": ToolSpec("scale_workload", "Scale a simulated workload.", True, True),
    "run_recovery_procedure": ToolSpec("run_recovery_procedure", "Apply an approved recovery procedure.", True, True),
}


def _svc(incident_id: str):
    svc = Simulator.get(incident_id)
    if not svc:
        raise ValueError(f"no simulated state for incident {incident_id}; call Simulator.load first")
    return svc


def tool_get_service_health(incident_id: str, service: str = "web-api") -> Dict[str, Any]:
    s = _svc(incident_id)
    return {"service": service, "healthy": s.healthy, "version": s.version, "uptime_s": s.uptime_s}


def tool_get_metrics(incident_id: str, service: str = "web-api") -> Dict[str, Any]:
    s = _svc(incident_id)
    return {
        "service": service,
        "cpu_percent": s.cpu_percent,
        "memory_percent": s.memory_percent,
        "request_rate_rps": s.request_rate_rps,
        "error_rate_percent": s.error_rate_percent,
        "p99_latency_ms": s.p99_latency_ms,
    }


def tool_get_logs(incident_id: str, service: str = "web-api", limit: int = 20) -> Dict[str, Any]:
    s = _svc(incident_id)
    limit = max(1, min(int(limit or 20), 100))
    return {"service": service, "logs": s.logs[-limit:]}


def tool_get_recent_errors(incident_id: str, service: str = "web-api", limit: int = 20) -> Dict[str, Any]:
    s = _svc(incident_id)
    return {"service": service, "errors": s.errors[:limit]}


def tool_get_infra_status(incident_id: str) -> Dict[str, Any]:
    s = _svc(incident_id)
    return {
        "cpu_percent": s.cpu_percent,
        "memory_percent": s.memory_percent,
        "db_reachable": s.db_reachable,
        "db_latency_ms": s.db_latency_ms,
        "healthy": s.healthy,
    }


def tool_get_k8s_status(incident_id: str, namespace: str = "default") -> Dict[str, Any]:
    s = _svc(incident_id)
    return {"namespace": namespace, "pods": s.pods}


def tool_get_deployment_info(incident_id: str, service: str = "web-api") -> Dict[str, Any]:
    s = _svc(incident_id)
    return {"service": service, "version": s.version, "deployments": s.deployments}


_HANDLERS: Dict[str, Callable[..., Dict[str, Any]]] = {
    "get_service_health": tool_get_service_health,
    "get_metrics": tool_get_metrics,
    "get_logs": tool_get_logs,
    "get_recent_errors": tool_get_recent_errors,
    "get_infra_status": tool_get_infra_status,
    "get_k8s_status": tool_get_k8s_status,
    "get_deployment_info": tool_get_deployment_info,
}


def execute_tool(tool: str, args: Dict[str, Any], timeout_s: int = 10) -> Dict[str, Any]:
    """Execute a diagnostic tool with validation + timing. Raises on unknown tool."""
    if tool not in _HANDLERS and tool not in MUTATING_TOOLS and tool != "search_runbooks":
        raise ValueError(f"unknown tool: {tool}")
    if tool in MUTATING_TOOLS:
        raise PermissionError(f"mutating tool '{tool}' must go through execute_remediation with approval")
    if tool == "search_runbooks":
        from ..rag.pipeline import search as rag_search

        query = str(args.get("query", ""))
        top_k = int(args.get("top_k", 3))
        incident_type = args.get("incident_type")
        return {"results": rag_search(query, top_k=top_k, incident_type=incident_type)}
    handler = _HANDLERS[tool]
    start = time.monotonic()
    try:
        # Basic arg validation: incident_id required
        if "incident_id" not in args:
            raise ValueError("incident_id is required")
        result = handler(**{k: v for k, v in args.items() if v is not None})
        result["_tool"] = tool
        result["_duration_ms"] = int((time.monotonic() - start) * 1000)
        return result
    except TypeError as e:
        raise ValueError(f"invalid args for {tool}: {e}")


def execute_remediation(
    action: str, incident_id: str, target: str, parameters: Dict[str, Any] | None, approved: bool = False
) -> Dict[str, Any]:
    if action not in ALLOWED_REMEDIATIONS:
        raise ValueError(f"remediation action not allowed: {action}")
    if not approved:
        raise PermissionError(f"remediation '{action}' requires human approval")
    if not target:
        raise ValueError("remediation target is required")
    result = Simulator.apply_remediation(incident_id, action, target, parameters or {})
    result["_action"] = action
    result["_target"] = target
    return result


def list_tools() -> List[Dict[str, Any]]:
    return [
        {"name": s.name, "description": s.description, "mutating": s.mutating, "requires_approval": s.requires_approval}
        for s in TOOL_SPECS.values()
    ]
