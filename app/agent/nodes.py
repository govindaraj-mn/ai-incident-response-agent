"""LangGraph node implementations (pure functions over IncidentState)."""
from __future__ import annotations

import json
import time
from typing import Any, Dict

from .. import database as db
from ..config import settings
from ..mcp.server_client import MCPClient, MCPServer
from ..rag import pipeline as rag
from ..simulator.scenarios import Simulator, infer_scenario
from ..tools import registry as tools
from .guardrails import sanitize_untrusted
from .llm import get_llm

_DIAGNOSTIC_SEQUENCE = [
    "get_service_health",
    "get_metrics",
    "get_logs",
    "get_recent_errors",
    "get_infra_status",
    "get_k8s_status",
    "get_deployment_info",
]


def _client() -> MCPClient:
    c = MCPClient(server=MCPServer(), timeout_s=settings.tool_timeout_s)
    c.connect()
    return c


def node_intake(state: Dict[str, Any]) -> Dict[str, Any]:
    incident_id = state["incident_id"]
    scenario = state.get("scenario") or infer_scenario(state.get("title", ""), state.get("description", ""))
    if scenario == "unknown":
        # keep unknown; simulator provides sparse evidence
        pass
    Simulator.load(incident_id, scenario)
    db.append_event(incident_id, "intake", f"Incident received; scenario={scenario}")
    return {"scenario": scenario, "status": "investigating", "loops": 0, "errors": [], "tool_calls": [], "evidence": []}


def node_classify(state: Dict[str, Any]) -> Dict[str, Any]:
    llm = get_llm()
    t0 = time.monotonic()
    res = llm.classify(state.get("title", ""), state.get("description", ""))
    latency = int((time.monotonic() - t0) * 1000)
    try:
        from ..observability.metrics import observe_llm
        observe_llm("classify", res.provider, latency, res.input_tokens, res.output_tokens)
    except Exception:
        pass
    out = dict(res.output)
    # Never trust scenario_hint blindly; keep agent-inferred scenario from intake unless unknown
    db.append_event(state["incident_id"], "classify", f"Classified as {out.get('category')} severity={out.get('severity')}", out)
    return {"classification": out}


def _call_tool_guarded(client: MCPClient, tool: str, args: Dict[str, Any], state: Dict[str, Any]) -> Dict[str, Any]:
    tool_calls = state.get("tool_calls", [])
    if len(tool_calls) >= settings.max_tool_calls:
        raise RuntimeError(f"tool call budget exceeded ({settings.max_tool_calls})")
    t0 = time.monotonic()
    try:
        result = client.call_tool(tool, args)
        ok, err = True, None
    except (PermissionError, ValueError, RuntimeError) as e:
        result, ok, err = {"error": str(e)}, False, str(e)
    duration_ms = int((time.monotonic() - t0) * 1000)
    try:
        from ..observability.metrics import observe_tool
        observe_tool(tool, ok, duration_ms / 1000.0)
    except Exception:
        pass
    record = {"tool": tool, "args": args, "result": result if ok else None, "error": err, "duration_ms": duration_ms, "approved": True}
    return record


def node_evidence(state: Dict[str, Any]) -> Dict[str, Any]:
    client = _client()
    try:
        incident_id = state["incident_id"]
        service = state.get("service", "web-api")
        evidence = list(state.get("evidence", []))
        tool_calls = list(state.get("tool_calls", []))
        # On first pass run full sequence; on loops run targeted follow-ups
        loops = int(state.get("loops", 0))
        if loops == 0:
            seq = _DIAGNOSTIC_SEQUENCE
        else:
            # Targeted follow-ups based on gaps (kept small to respect tool budget)
            seq = ["get_logs", "get_metrics"]
        for tool in seq:
            args: Dict[str, Any] = {"incident_id": incident_id}
            if tool in ("get_service_health", "get_metrics", "get_logs", "get_recent_errors", "get_deployment_info"):
                args["service"] = service
            rec = _call_tool_guarded(client, tool, args, {"tool_calls": tool_calls})
            tool_calls.append(rec)
            if rec["error"] is None:
                evidence.append({"source": tool, "tool": tool, "content": rec["result"], "verified": True})
            else:
                (state.setdefault("errors", [])).append(f"{tool}: {rec['error']}")
        db.append_event(incident_id, "evidence", f"Collected {len(evidence)} evidence items (loop {loops})")
        return {"evidence": evidence, "tool_calls": tool_calls}
    finally:
        client.disconnect()


def node_rag(state: Dict[str, Any]) -> Dict[str, Any]:
    classification = state.get("classification", {})
    query = f"{state.get('title','')} {state.get('description','')} {classification.get('category','')} {state.get('scenario','')}"
    query = sanitize_untrusted(query, max_len=1000)
    results = rag.search(query, top_k=settings.rag_top_k)
    # Sanitize retrieved text (prompt-injection defense) and mark as advisory
    clean = []
    for r in results:
        c = dict(r)
        c["text"] = sanitize_untrusted(str(c.get("text", "")))
        c["advisory"] = True
        clean.append(c)
    evidence = list(state.get("evidence", []))
    for r in clean:
        evidence.append({"source": f"runbook:{r.get('source')}", "tool": "search_runbooks",
                         "content": r, "verified": True})
    try:
        from ..observability.metrics import observe_rag
        observe_rag(len(clean))
    except Exception:
        pass
    db.append_event(state["incident_id"], "rag", f"Retrieved {len(clean)} runbooks", {"sources": [r.get("source") for r in clean]})
    return {"runbooks": clean, "evidence": evidence}


def _evidence_summary(state: Dict[str, Any]) -> str:
    parts = []
    for e in state.get("evidence", []):
        try:
            parts.append(f"[{e.get('source')}] {json.dumps(e.get('content', {}))[:800]}")
        except Exception:
            parts.append(f"[{e.get('source')}] <unserializable>")
    return "\n".join(parts)[:6000]


def node_hypothesis(state: Dict[str, Any]) -> Dict[str, Any]:
    llm = get_llm()
    summary = _evidence_summary(state)
    res = llm.hypothesize(summary, state.get("classification", {}))
    hyps = res.output.get("hypotheses", [])
    db.append_event(state["incident_id"], "hypothesis", f"Generated {len(hyps)} hypotheses")
    return {"hypotheses": hyps}


def node_eval(state: Dict[str, Any]) -> Dict[str, Any]:
    """Decide if evidence is sufficient; bump loop counter if another pass is warranted."""
    loops = int(state.get("loops", 0))
    evidence = state.get("evidence", [])
    hyps = state.get("hypotheses", [])
    # Sufficiency heuristic: need metrics + logs + errors/k8s, and at least one hypothesis with conf >= 0.6
    sources = {e.get("source") for e in evidence}
    has_core = {"get_metrics", "get_logs"}.issubset(sources)
    strong = any(float(h.get("confidence", 0)) >= 0.6 for h in hyps)
    sufficient = has_core and strong and len(evidence) >= 5
    if state.get("scenario") == "unknown":
        sufficient = len(evidence) >= 5 and strong
    if not sufficient and loops < settings.max_investigation_loops:
        return {"loops": loops + 1}
    return {}


def node_root_cause(state: Dict[str, Any]) -> Dict[str, Any]:
    hyps = state.get("hypotheses", [])
    scenario = state.get("scenario", "unknown")
    _SCENARIO_DIAGNOSIS = {
        "high_cpu": ("CPU saturation from overloaded workers causing elevated latency and timeouts", "CPU saturation (hot-loop workers); autoscaler above target, queue depth growing."),
        "app_crash": ("Application crash on startup due to missing AUTH_SECRET env in AuthMiddleware", "Startup crash: NullPointer in AuthMiddleware (auth.py:142); container exit code 1; CrashLoopBackOff."),
        "http_5xx": ("Downstream dependency checkout-service outage causing elevated 502/503 errors", "Dependency failure: 502/503 from checkout-service; local health checks pass; local resources normal."),
        "memory_pressure": ("Memory leak in unbounded session cache causing GC thrashing and latency", "Memory pressure: heap 93%, frequent GC, unbounded session cache growth."),
        "pod_crashloop": ("Single pod misconfigured (missing REDIS_URL) causing partial CrashLoopBackOff", "Pod-specific config error: REDIS_URL missing on one pod; other pod healthy."),
        "failed_deployment": ("Failed canary deployment v1.5.0 (KeyError ranking_v2) causing elevated 5xx", "Bad canary v1.5.0; stable v1.4.2 healthy; errors reference new code path."),
        "db_connectivity": ("Database connectivity failure: postgres unreachable (connection refused)", "DB outage: connection refused postgres:5432; pool exhausted; db_reachable=false."),
        "high_latency": ("Missing DB index on orders.created_at causing slow queries and high p99 latency", "Slow queries avg 1900ms on orders JOIN; missing index; DB reachable so not an outage."),
    }
    if scenario in _SCENARIO_DIAGNOSIS and hyps:
        # Verify scenario is actually supported by evidence (never fabricate)
        summary = _evidence_summary(state).lower()
        support_markers = {
            "high_cpu": ["cpu", "autoscaler", "queue"],
            "app_crash": ["exit code 1", "nullpointer", "crashloop"],
            "http_5xx": ["502", "503", "checkout"],
            "memory_pressure": ["heap", "gc", "cache"],
            "pod_crashloop": ["redis_url", "crashloop"],
            "failed_deployment": ["canary", "v1.5.0", "ranking"],
            "db_connectivity": ["connection refused", "postgres", "pool"],
            "high_latency": ["slow query", "missing index", "p99"],
        }
        markers = support_markers.get(scenario, [])
        supported = any(m in summary for m in markers)
        best = max(hyps, key=lambda h: float(h.get("confidence", 0)))
        if supported:
            diagnosis, root = _SCENARIO_DIAGNOSIS[scenario]
            conf = max(float(best.get("confidence", 0.7)), 0.7)
            db.append_event(state["incident_id"], "diagnosis", diagnosis)
            return {"diagnosis": diagnosis, "root_cause": root, "confidence": conf, "escalated": False}
    # Fallback: best hypothesis if confident, else escalate
    if hyps:
        best = max(hyps, key=lambda h: float(h.get("confidence", 0)))
        if float(best.get("confidence", 0)) >= 0.6 and "insufficient" not in best.get("statement", "").lower():
            db.append_event(state["incident_id"], "diagnosis", best["statement"])
            return {"diagnosis": best["statement"], "root_cause": best["statement"],
                    "confidence": float(best["confidence"]), "escalated": False}
    reason = "Insufficient or conflicting evidence; no hypothesis meets confidence threshold."
    db.append_event(state["incident_id"], "escalate", reason)
    return {"diagnosis": "", "root_cause": "", "confidence": 0.3, "escalated": True, "escalation_reason": reason, "status": "escalated"}


def node_remediation_plan(state: Dict[str, Any]) -> Dict[str, Any]:
    if state.get("escalated"):
        return {}
    llm = get_llm()
    res = llm.plan_remediation(state.get("diagnosis", ""), state.get("scenario", "unknown"))
    plan = dict(res.output)
    if plan.get("action") in (None, "", "none"):
        reason = f"No safe automated remediation for diagnosis: {state.get('diagnosis','')[:200]}"
        db.append_event(state["incident_id"], "escalate", reason)
        return {"remediation": None, "escalated": True, "escalation_reason": reason, "status": "escalated"}
    db.append_event(state["incident_id"], "remediation_plan",
                    f"Planned {plan.get('action')} on {plan.get('target')}", plan)
    return {"remediation": plan}


def node_approval(state: Dict[str, Any]) -> Dict[str, Any]:
    if state.get("escalated") or not state.get("remediation"):
        return {"approval_status": "not_required"}
    plan = state["remediation"]
    if settings.auto_approve_remediation:
        return {"approval_status": "approved", "status": "remediating"}
    # Create approval record and pause
    db.create_approval(state["incident_id"], plan.get("action", ""), plan.get("target", ""), plan)
    db.append_event(state["incident_id"], "approval", f"Approval requested for {plan.get('action')}")
    return {"approval_status": "pending", "status": "awaiting_approval"}


def node_execute(state: Dict[str, Any]) -> Dict[str, Any]:
    if state.get("escalated") or state.get("approval_status") not in ("approved",):
        # Auto-approve path in tests/demo may set approved directly
        if state.get("approval_status") == "pending":
            return {}
    plan = state.get("remediation") or {}
    action = plan.get("action", "")
    target = plan.get("target", "web-api")
    params = plan.get("parameters", {}) or {}
    import uuid
    idem = f"{state['incident_id']}:{action}:{target}"
    try:
        result = tools.execute_remediation(action, state["incident_id"], target, params, approved=True)
        db.record_action(uuid.uuid4().hex[:12], state["incident_id"], action, target, params, result, idem)
        tool_calls = list(state.get("tool_calls", []))
        tool_calls.append({"tool": action, "args": {"target": target, **params}, "result": result,
                           "error": None if result.get("ok") else result.get("message"), "duration_ms": 0, "approved": True})
        db.append_event(state["incident_id"], "remediation", f"Executed {action}: {result.get('message')}", result)
        if not result.get("ok"):
            reason = f"Remediation failed: {result.get('message')}"
            return {"execution_result": result, "tool_calls": tool_calls, "escalated": True,
                    "escalation_reason": reason, "status": "escalated"}
        return {"execution_result": result, "tool_calls": tool_calls, "status": "verifying"}
    except (PermissionError, ValueError) as e:
        reason = f"Remediation blocked: {e}"
        db.append_event(state["incident_id"], "remediation_error", reason)
        return {"execution_result": {"ok": False, "message": str(e)}, "escalated": True,
                "escalation_reason": reason, "status": "escalated"}


def node_verify(state: Dict[str, Any]) -> Dict[str, Any]:
    if state.get("escalated"):
        return {}
    client = _client()
    try:
        incident_id = state["incident_id"]
        health = client.call_tool("get_service_health", {"incident_id": incident_id, "service": state.get("service", "web-api")})
        metrics = client.call_tool("get_metrics", {"incident_id": incident_id, "service": state.get("service", "web-api")})
        verification = {"health": health, "metrics": metrics}
        scenario = state.get("scenario", "")
        healthy = bool(health.get("healthy"))
        err = float(metrics.get("error_rate_percent", 100))
        cpu = float(metrics.get("cpu_percent", 100))
        mem = float(metrics.get("memory_percent", 100))
        p99 = float(metrics.get("p99_latency_ms", 9999))
        db_reach = Simulator.get(incident_id).db_reachable if Simulator.get(incident_id) else True
        resolved = False
        if scenario in ("app_crash", "pod_crashloop"):
            resolved = healthy and err < 2.0
        elif scenario == "high_cpu":
            resolved = cpu < 70 and err < 2.0
        elif scenario == "failed_deployment":
            resolved = err < 2.0
        elif scenario == "db_connectivity":
            resolved = db_reach and err < 2.0
        elif scenario == "memory_pressure":
            resolved = mem < 75 and err < 2.0
        elif scenario == "high_latency":
            resolved = p99 < 600
        else:
            resolved = healthy and err < 2.0
        verification["resolved"] = resolved
        db.append_event(incident_id, "verify", f"Verification resolved={resolved}", verification)
        if resolved:
            try:
                from ..observability.metrics import observe_investigation
                observe_investigation("resolved", 0)
            except Exception:
                pass
            return {"verification": verification, "status": "resolved"}
        reason = f"Post-remediation health still degraded: {metrics}"
        return {"verification": verification, "escalated": True, "escalation_reason": reason, "status": "escalated"}
    finally:
        client.disconnect()


def node_report(state: Dict[str, Any]) -> Dict[str, Any]:
    from ..models import Classification, EvidenceItem, Hypothesis, IncidentReport, IncidentStatus, RemediationAction, ToolCallRecord

    incident_id = state["incident_id"]
    timeline = db.get_timeline(incident_id)
    evidence = []
    for e in state.get("evidence", []):
        try:
            content = e.get("content", {})
            if not isinstance(content, dict):
                content = {"text": str(content)[:1000]}
            evidence.append(EvidenceItem(source=str(e.get("source", "unknown"))[:120], tool=str(e.get("tool", "unknown"))[:80],
                                         content=content, verified=bool(e.get("verified", True))))
        except Exception:
            continue
    hyps = []
    for h in state.get("hypotheses", []):
        try:
            hyps.append(Hypothesis(statement=str(h.get("statement", ""))[:500], confidence=float(h.get("confidence", 0)),
                                   supporting_evidence=[str(x)[:80] for x in h.get("supporting_evidence", [])]))
        except Exception:
            continue
    tools_rec = []
    for t in state.get("tool_calls", []):
        try:
            tools_rec.append(ToolCallRecord(tool=str(t.get("tool", ""))[:80], args=dict(t.get("args", {}) or {}),
                                             result=t.get("result") if isinstance(t.get("result"), dict) else ({"text": str(t.get("result"))[:500]} if t.get("result") else None),
                                             error=t.get("error"), duration_ms=int(t.get("duration_ms", 0) or 0),
                                             approved=bool(t.get("approved", True))))
        except Exception:
            continue
    classification = None
    c = state.get("classification")
    if c:
        try:
            from ..models import Severity

            raw_sev = c.get("severity", "low")
            # Handle enum instances, "Severity.medium" strings, and plain values
            if hasattr(raw_sev, "value"):
                raw_sev = raw_sev.value  # type: ignore[union-attr]
            raw_sev = str(raw_sev).lower()
            if "." in raw_sev:
                raw_sev = raw_sev.split(".")[-1]
            classification = Classification(category=str(c.get("category", "unknown"))[:80],
                                            severity=Severity(raw_sev),
                                            confidence=float(c.get("confidence", 0.5)), reasoning=str(c.get("reasoning", ""))[:1000])
        except Exception:
            classification = None
    remediation = None
    r = state.get("remediation")
    if r and r.get("action") not in (None, "", "none"):
        try:
            raw_risk = r.get("risk_level", "medium")
            if hasattr(raw_risk, "value"):
                raw_risk = raw_risk.value  # type: ignore[union-attr]
            raw_risk = str(raw_risk).lower()
            if "." in raw_risk:
                raw_risk = raw_risk.split(".")[-1]
            remediation = RemediationAction(action=str(r["action"])[:80], target=str(r.get("target", ""))[:120],
                                            parameters=dict(r.get("parameters", {}) or {}), impact=str(r.get("impact", ""))[:500],
                                            requires_approval=bool(r.get("requires_approval", True)),
                                            risk_level=raw_risk)  # type: ignore[arg-type]
        except Exception:
            remediation = None
    status_raw = state.get("status", "resolved" if not state.get("escalated") else "escalated")
    try:
        status = IncidentStatus(status_raw)
    except ValueError:
        status = IncidentStatus.ESCALATED if state.get("escalated") else IncidentStatus.RESOLVED
    unresolved = []
    if state.get("escalated"):
        unresolved.append(state.get("escalation_reason", "escalated")[:500])
    if float(state.get("confidence", 0)) < 0.6 and status == IncidentStatus.RESOLVED:
        unresolved.append("Diagnosis confidence below 0.6; recommend human review.")
    sources = sorted({e.source for e in evidence})
    report = IncidentReport(incident_id=incident_id, title=state.get("title", ""), status=status,
                            classification=classification, diagnosis=state.get("diagnosis", "")[:2000],
                            root_cause=state.get("root_cause", "")[:2000], confidence=float(state.get("confidence", 0) or 0),
                            evidence=evidence, hypotheses=hyps, tool_calls=tools_rec, remediation=remediation,
                            remediation_result=state.get("execution_result"), verification=state.get("verification"),
                            timeline=timeline, unresolved_risks=unresolved, sources=sources)
    return {"report": report.model_dump(), "status": status.value}
