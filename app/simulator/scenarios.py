"""Deterministic local incident simulator with internally consistent evidence.

Each scenario defines a fixed ground-truth state. Tools read from that state.
Remediation mutates the state so post-remediation verification observes recovery.
The agent never receives the expected root cause directly.
"""
from __future__ import annotations

import copy
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional


SCENARIO_IDS = [
    "high_cpu",
    "app_crash",
    "http_5xx",
    "memory_pressure",
    "pod_crashloop",
    "failed_deployment",
    "db_connectivity",
    "high_latency",
]


def infer_scenario(title: str, description: str) -> str:
    t = f"{title} {description}".lower()
    # Most specific first. pod_crashloop requires partial/degraded markers;
    # bare crashloop without them is treated as app_crash (all pods down).
    if "crashloop" in t or "crash loop" in t:
        if any(m in t for m in ["1/2", "degraded", "one pod", "partial", "redis_url", " pod "]):
            return "pod_crashloop"
        # "pod crashloop" phrasing without partial markers still leans pod-specific
        if "pod" in t and "crash" in t:
            return "pod_crashloop"
        return "app_crash"
    if "canary" in t or "v1.5.0" in t or "ranking_v2" in t:
        return "failed_deployment"
    if "connection refused" in t or "postgres" in t or "pool exhausted" in t:
        return "db_connectivity"
    if "database" in t or "db " in t or "connectivity" in t:
        # 'slow query' mentions db but is a latency issue, not an outage
        if "slow query" in t or "missing index" in t:
            return "high_latency"
        return "db_connectivity"
    if "deploy" in t or "release" in t or "rollback" in t:
        return "failed_deployment"
    if "heap" in t or "gc thrash" in t or "session cache" in t or "oom" in t or "memory" in t:
        return "memory_pressure"
    if "502" in t or "503" in t or "checkout-service" in t or "bad gateway" in t:
        return "http_5xx"
    if "5xx" in t or "500" in t or "error rate" in t:
        # canary errors already handled above; remaining 5xx with dependency markers handled too
        if "cpu" in t and ("94" in t or "autoscaler" in t or "queue" in t):
            return "high_cpu"
        return "http_5xx"
    if "cpu" in t and any(m in t for m in ["94", "95", "utilization", "autoscaler", "queue", "saturation"]):
        return "high_cpu"
    if "slow query" in t or "missing index" in t or "p99" in t or "latency" in t or "slow" in t:
        return "high_latency"
    if "crash" in t or "unhealthy" in t or "not responding" in t or "exit code 1" in t or "nullpointer" in t:
        return "app_crash"
    if "cpu" in t:
        return "high_cpu"
    if "timeout" in t:
        # lone timeouts without cpu markers: treat as latency, unless error-rate context
        return "high_latency"
    return "unknown"


@dataclass
class SimulatedService:
    scenario: str
    healthy: bool = True
    cpu_percent: float = 25.0
    memory_percent: float = 45.0
    request_rate_rps: float = 120.0
    error_rate_percent: float = 0.2
    p99_latency_ms: float = 180.0
    uptime_s: int = 86400
    version: str = "v1.4.2"
    previous_version: str = "v1.4.1"
    db_reachable: bool = True
    db_latency_ms: float = 5.0
    pods: List[Dict[str, Any]] = field(default_factory=list)
    deployments: List[Dict[str, Any]] = field(default_factory=list)
    logs: List[str] = field(default_factory=list)
    errors: List[Dict[str, Any]] = field(default_factory=list)
    remediated: bool = False
    notes: str = ""


def _base_pods(status: str = "Running", restarts: int = 0) -> List[Dict[str, Any]]:
    return [
        {"name": "web-api-7d9c4f6b5d-abc12", "status": status, "restarts": restarts, "cpu": "250m", "memory": "512Mi"},
        {"name": "web-api-7d9c4f6b5d-def34", "status": status, "restarts": restarts, "cpu": "240m", "memory": "500Mi"},
    ]


def build_scenario(scenario: str) -> SimulatedService:
    s = SimulatedService(scenario=scenario)
    if scenario == "high_cpu":
        s.healthy = True
        s.cpu_percent = 94.5
        s.memory_percent = 62.0
        s.error_rate_percent = 1.8
        s.p99_latency_ms = 640.0
        s.pods = _base_pods()
        s.pods[0]["cpu"] = "950m"
        s.deployments = [{"name": "web-api", "version": "v1.4.2", "status": "Progressing", "replicas": "2/2"}]
        s.logs = [
            "INFO web-api request completed status=200 latency=120ms",
            "WARN autoscaler cpu utilization 94% above target 70%",
            "WARN worker queue depth growing: 412 pending jobs",
            "INFO gc pause 12ms",
            "WARN upstream timeout rate rising: 1.8% errors",
        ]
        s.errors = [{"type": "TimeoutError", "count": 87, "message": "upstream request timed out after 2000ms"}]
        s.notes = "CPU saturation from hot loop in image thumbnail worker."
    elif scenario == "app_crash":
        s.healthy = False
        s.cpu_percent = 5.0
        s.memory_percent = 30.0
        s.request_rate_rps = 0.0
        s.error_rate_percent = 100.0
        s.p99_latency_ms = 0.0
        s.pods = _base_pods(status="CrashLoopBackOff", restarts=17)
        s.deployments = [{"name": "web-api", "version": "v1.4.2", "status": "Available: 0/2", "replicas": "0/2"}]
        s.logs = [
            "INFO web-api starting version=v1.4.2",
            "ERROR unhandled exception: NullPointer in AuthMiddleware (auth.py:142)",
            "ERROR container exited with code 1",
            "INFO back-off restarting failed container (restart #17)",
        ]
        s.errors = [{"type": "CrashError", "count": 34, "message": "container exited code=1 auth.py:142 NullPointer"}]
        s.notes = "Crash on startup due to missing AUTH_SECRET env in v1.4.2."
    elif scenario == "http_5xx":
        s.healthy = True
        s.cpu_percent = 55.0
        s.error_rate_percent = 12.4
        s.p99_latency_ms = 890.0
        s.pods = _base_pods()
        s.deployments = [{"name": "web-api", "version": "v1.4.2", "status": "Available", "replicas": "2/2"}]
        s.logs = [
            "ERROR GET /api/orders status=500 upstream checkout-service 502 Bad Gateway",
            "ERROR GET /api/orders status=503 connection reset by peer",
            "INFO health check passing locally; dependency checkout-service failing",
        ]
        s.errors = [
            {"type": "HTTP502", "count": 412, "message": "Bad Gateway from checkout-service"},
            {"type": "HTTP503", "count": 188, "message": "Service Unavailable checkout-service"},
        ]
        s.notes = "Downstream dependency checkout-service outage, not local code."
    elif scenario == "memory_pressure":
        s.healthy = True
        s.cpu_percent = 48.0
        s.memory_percent = 93.0
        s.error_rate_percent = 3.1
        s.p99_latency_ms = 720.0
        s.pods = _base_pods()
        s.deployments = [{"name": "web-api", "version": "v1.4.2", "status": "Available", "replicas": "2/2"}]
        s.logs = [
            "WARN heap usage 93% (1420MB/1520MB limit)",
            "WARN gc frequent: 45 collections in 5m, avg pause 240ms",
            "ERROR OOMKilled detected on sibling worker-3 (historical)",
            "INFO cache size 980MB, unbounded growth suspected in session cache",
        ]
        s.errors = [{"type": "MemoryWarning", "count": 56, "message": "heap above 90%, gc thrashing"}]
        s.notes = "Memory leak in session cache."
    elif scenario == "pod_crashloop":
        s.healthy = False
        s.cpu_percent = 12.0
        s.error_rate_percent = 68.0
        s.pods = [
            {"name": "web-api-7d9c4f6b5d-abc12", "status": "CrashLoopBackOff", "restarts": 23, "cpu": "50m", "memory": "128Mi"},
            {"name": "web-api-7d9c4f6b5d-def34", "status": "Running", "restarts": 2, "cpu": "240m", "memory": "500Mi"},
        ]
        s.deployments = [{"name": "web-api", "version": "v1.4.2", "status": "Degraded 1/2", "replicas": "1/2"}]
        s.logs = [
            "ERROR liveness probe failed: HTTP 500 on /healthz (pod abc12)",
            "ERROR container web-api terminated: OOMKilled? No - exit code 137? Actually code 1: config validation failed: REDIS_URL missing",
            "INFO pod def34 serving traffic normally",
        ]
        s.errors = [{"type": "ConfigError", "count": 23, "message": "REDIS_URL missing in pod abc12"}]
        s.notes = "One pod misconfigured (missing REDIS_URL), other healthy."
    elif scenario == "failed_deployment":
        s.healthy = True
        s.cpu_percent = 40.0
        s.error_rate_percent = 8.9
        s.version = "v1.5.0"
        s.previous_version = "v1.4.2"
        s.pods = _base_pods()
        s.deployments = [
            {"name": "web-api", "version": "v1.5.0", "status": "Progressing (canary 25%)", "replicas": "3/4"},
            {"name": "web-api-stable", "version": "v1.4.2", "status": "Available", "replicas": "3/3"},
        ]
        s.logs = [
            "INFO deployment v1.5.0 rollout started (canary 25%)",
            "ERROR canary pods: elevated 5xx 8.9% vs baseline 0.2%",
            "WARN SLO burn rate 4x threshold; auto-rollback armed",
            "INFO stable v1.4.2 serving 75% traffic normally",
        ]
        s.errors = [{"type": "HTTP500", "count": 231, "message": "canary v1.5.0 /api/search 500 KeyError: 'ranking_v2'"}]
        s.notes = "Bad canary v1.5.0; rollback to v1.4.2 fixes it."
    elif scenario == "db_connectivity":
        s.healthy = True
        s.cpu_percent = 35.0
        s.error_rate_percent = 21.0
        s.p99_latency_ms = 2500.0
        s.db_reachable = False
        s.db_latency_ms = 10000.0
        s.pods = _base_pods()
        s.deployments = [{"name": "web-api", "version": "v1.4.2", "status": "Available", "replicas": "2/2"}]
        s.logs = [
            "ERROR db connection failed: connection refused postgres:5432 (timeout 5s)",
            "ERROR query failed: could not connect to server; retry 3/3",
            "INFO connection pool exhausted: 50/50 in use, waiting",
        ]
        s.errors = [{"type": "DBConnectionError", "count": 540, "message": "connection refused postgres:5432"}]
        s.notes = "Security group change blocked postgres port."
    elif scenario == "high_latency":
        s.healthy = True
        s.cpu_percent = 42.0
        s.error_rate_percent = 0.9
        s.p99_latency_ms = 2400.0
        s.request_rate_rps = 130.0
        s.pods = _base_pods()
        s.deployments = [{"name": "web-api", "version": "v1.4.2", "status": "Available", "replicas": "2/2"}]
        s.logs = [
            "INFO p99 latency 2400ms (SLO 500ms); p50 320ms normal",
            "WARN slow query: SELECT orders JOIN line_items avg 1900ms, missing index on orders.created_at",
            "INFO cache hit rate 92% normal; db is bottleneck",
        ]
        s.errors = [{"type": "SlowQuery", "count": 190, "message": "orders query avg 1900ms missing index"}]
        s.notes = "Missing DB index on orders.created_at."
    else:  # unknown / ambiguous: sparse conflicting evidence
        s.healthy = True
        s.cpu_percent = 38.0
        s.memory_percent = 50.0
        s.error_rate_percent = 1.1
        s.p99_latency_ms = 300.0
        s.pods = _base_pods()
        s.deployments = [{"name": "web-api", "version": "v1.4.2", "status": "Available", "replicas": "2/2"}]
        s.logs = ["INFO service nominal; no clear anomaly in sampled window"]
        s.errors = []
        s.notes = "Insufficient evidence."
    return s


class Simulator:
    """Stateful per-incident simulator. One instance per incident id."""

    _store: Dict[str, SimulatedService] = {}

    @classmethod
    def load(cls, incident_id: str, scenario: str) -> SimulatedService:
        if incident_id not in cls._store:
            cls._store[incident_id] = build_scenario(scenario)
        return cls._store[incident_id]

    @classmethod
    def get(cls, incident_id: str) -> Optional[SimulatedService]:
        return cls._store.get(incident_id)

    @classmethod
    def reset(cls, incident_id: str | None = None) -> None:
        if incident_id:
            cls._store.pop(incident_id, None)
        else:
            cls._store.clear()

    @classmethod
    def apply_remediation(cls, incident_id: str, action: str, target: str, params: Dict[str, Any]) -> Dict[str, Any]:
        svc = cls._store.get(incident_id)
        if not svc:
            return {"ok": False, "message": "no simulated state for incident"}
        # Idempotent-ish: if already remediated and action matches, report already-fixed.
        if action == "restart_service":
            if svc.scenario in ("app_crash", "pod_crashloop", "high_cpu", "memory_pressure"):
                svc.healthy = True
                svc.cpu_percent = 24.0
                svc.memory_percent = 44.0
                svc.error_rate_percent = 0.2
                svc.request_rate_rps = 120.0
                svc.p99_latency_ms = 170.0
                svc.pods = _base_pods()
                svc.logs = svc.logs + ["INFO remediation: service restarted by operator; health checks passing"]
                svc.remediated = True
                return {"ok": True, "message": f"{target} restarted; health checks passing"}
            svc.logs.append("INFO restart executed; no state change (scenario not crash-related)")
            return {"ok": True, "message": "restart executed; service already stable", "no_change": True}
        if action == "rollback_deployment":
            if svc.scenario == "failed_deployment":
                svc.version = svc.previous_version
                svc.error_rate_percent = 0.2
                svc.p99_latency_ms = 180.0
                svc.deployments = [{"name": "web-api", "version": svc.version, "status": "Available (rolled back)", "replicas": "2/2"}]
                svc.logs = svc.logs + ["INFO rollback to v1.4.2 complete; canary errors resolved"]
                svc.remediated = True
                return {"ok": True, "message": f"rolled back to {svc.version}"}
            return {"ok": False, "message": "rollback not applicable to this scenario"}
        if action == "scale_workload":
            replicas = int(params.get("replicas", 4))
            if svc.scenario in ("high_cpu", "http_5xx", "high_latency"):
                svc.cpu_percent = max(28.0, svc.cpu_percent / 2)
                svc.p99_latency_ms = min(svc.p99_latency_ms, 220.0)
                if svc.scenario == "high_cpu":
                    svc.error_rate_percent = 0.3
                    svc.remediated = True
                svc.logs = svc.logs + [f"INFO scaled to {replicas} replicas; load redistributed"]
                return {"ok": True, "message": f"scaled to {replicas} replicas", "cpu": svc.cpu_percent}
            svc.logs.append("INFO scale executed; marginal effect")
            return {"ok": True, "message": "scaled; marginal effect", "no_change": True}
        if action == "run_recovery_procedure":
            proc = params.get("procedure", "")
            if svc.scenario == "db_connectivity" and any(k in proc.lower() for k in ("db", "postgres", "network")):
                svc.db_reachable = True
                svc.db_latency_ms = 6.0
                svc.error_rate_percent = 0.3
                svc.p99_latency_ms = 190.0
                svc.logs = svc.logs + ["INFO db connectivity restored (security group rule reverted)"]
                svc.remediated = True
                return {"ok": True, "message": "db connectivity restored"}
            if svc.scenario == "memory_pressure" and ("cache" in proc.lower() or "memory" in proc.lower()):
                svc.memory_percent = 46.0
                svc.error_rate_percent = 0.2
                svc.p99_latency_ms = 180.0
                svc.logs = svc.logs + ["INFO session cache cleared/flushed; heap normalized"]
                svc.remediated = True
                return {"ok": True, "message": "cache flushed; memory normalized"}
            if svc.scenario == "high_latency" and ("index" in proc.lower() or "db" in proc.lower()):
                svc.p99_latency_ms = 190.0
                svc.error_rate_percent = 0.2
                svc.logs = svc.logs + ["INFO index on orders.created_at created; slow queries resolved"]
                svc.remediated = True
                return {"ok": True, "message": "index created; latency normalized"}
            return {"ok": False, "message": f"recovery procedure '{proc}' not applicable"}
        return {"ok": False, "message": f"unknown remediation action: {action}"}


def snapshot(svc: SimulatedService) -> Dict[str, Any]:
    return {
        "scenario": svc.scenario,
        "healthy": svc.healthy,
        "cpu_percent": svc.cpu_percent,
        "memory_percent": svc.memory_percent,
        "request_rate_rps": svc.request_rate_rps,
        "error_rate_percent": svc.error_rate_percent,
        "p99_latency_ms": svc.p99_latency_ms,
        "version": svc.version,
        "db_reachable": svc.db_reachable,
        "db_latency_ms": svc.db_latency_ms,
    }
