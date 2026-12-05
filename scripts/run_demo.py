"""End-to-end demo: submit incident -> investigate -> approve -> verify -> report."""
from __future__ import annotations

import json
import sys

sys.path.insert(0, ".")

from app import database as db
from app.agent.workflow import investigate, resume_after_approval
from app.models import Incident
from app.rag import pipeline as rag
from app.simulator.scenarios import Simulator

DEMO = {
    "title": "High CPU utilization on web-api",
    "description": "CPU 94% sustained for 10m, autoscaler warnings, queue depth growing, timeout errors rising",
    "service": "web-api",
    "scenario": "high_cpu",
}

PRESETS = {
    "high_cpu": DEMO,
    "app_crash": {
        "title": "web-api crash looping",
        "description": "Service unhealthy, exit code 1 NullPointer auth.py:142",
        "service": "web-api",
        "scenario": "app_crash",
    },
    "http_5xx": {
        "title": "Elevated HTTP 5xx on web-api",
        "description": "GET /api/orders returning 502 Bad Gateway and 503 from upstream checkout-service",
        "service": "web-api",
        "scenario": "http_5xx",
    },
    "memory_pressure": {
        "title": "High memory usage and GC thrashing on web-api",
        "description": "Heap usage above 90%, frequent GC pauses, unbounded growth in session cache",
        "service": "web-api",
        "scenario": "memory_pressure",
    },
    "pod_crashloop": {
        "title": "Degraded web-api deployment (1/2 pods CrashLoopBackOff)",
        "description": "One pod crashing with config validation failed: REDIS_URL missing",
        "service": "web-api",
        "scenario": "pod_crashloop",
    },
    "failed_deployment": {
        "title": "Failed deployment canary v1.5.0",
        "description": "Canary elevated 5xx KeyError ranking_v2",
        "service": "web-api",
        "scenario": "failed_deployment",
    },
    "db_connectivity": {
        "title": "Database connectivity failure",
        "description": "connection refused postgres:5432",
        "service": "web-api",
        "scenario": "db_connectivity",
    },
    "high_latency": {
        "title": "High p99 latency on web-api",
        "description": "p99 latency 2400ms, slow query on orders table missing index on orders.created_at",
        "service": "web-api",
        "scenario": "high_latency",
    },
    "unknown": {
        "title": "Intermittent user reports of slow page loads",
        "description": "Users reporting occasional hiccups on web-api, no clear error spike",
        "service": "web-api",
        "scenario": "unknown",
    },
}


def main(scenario: str = "high_cpu") -> int:
    rag.load_runbooks()
    Simulator.reset()
    if scenario not in PRESETS:
        raise ValueError(f"Unknown scenario {scenario!r}. Choose from: {list(PRESETS)}")
    demo = PRESETS[scenario]
    print(f"==> Submitting incident: {demo['title']}")
    inc = Incident(title=demo["title"], description=demo["description"], service=demo["service"], scenario=demo["scenario"])
    db.save_incident(inc)
    print(f"    incident id: {inc.id}")
    result = investigate(inc)
    print(f"==> Investigation status: {result.get('status')}")
    print(f"    diagnosis: {result.get('diagnosis','')[:200]}")
    print(f"    remediation: {result.get('remediation')}")
    if result.get("status") == "awaiting_approval":
        print("==> Approving remediation as operator...")
        db.decide_approval(inc.id, True, "demo-operator", "demo approval")
        state = resume_after_approval(inc.id)
        print(f"==> After approval status: {state.get('status')}")
        print(f"    execution: {state.get('execution_result')}")
        print(f"    verification: {json.dumps(state.get('verification', {}).get('metrics', {}))[:300]}")
        result = state
    refreshed = db.get_incident(inc.id)
    if refreshed and refreshed.report:
        print("==> Final report:")
        print(f"    status={refreshed.report.status.value} confidence={refreshed.report.confidence}")
        print(f"    root_cause={refreshed.report.root_cause[:250]}")
        print(f"    evidence_sources={refreshed.report.sources}")
        print(f"    tool_calls={[t.tool for t in refreshed.report.tool_calls]}")
        print(f"    timeline_events={len(refreshed.report.timeline)}")
    print("==> Timeline:")
    for ev in db.get_timeline(inc.id):
        print(f"    [{ev['kind']}] {ev['message'][:120]}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1] if len(sys.argv) > 1 else "high_cpu"))
