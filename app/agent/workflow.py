"""LangGraph incident investigation workflow with conditional routing + bounded loops."""
from __future__ import annotations

import time
from typing import Any, Dict

from langgraph.graph import END, StateGraph

from .. import database as db
from ..config import settings
from ..models import Incident, IncidentStatus
from . import nodes as N
from .state import IncidentState


def _route_after_eval(state: Dict[str, Any]) -> str:
    # If eval bumped loops and evidence still insufficient -> collect more; else diagnose.
    # node_eval increments loops only when another pass is warranted (bounded by max loops).
    # We detect "another pass warranted" by checking whether loops increased and evidence thin.
    # Simpler: if loops < max and evidence < threshold, loop. Recompute here.
    loops = int(state.get("loops", 0))
    evidence = state.get("evidence", [])
    hyps = state.get("hypotheses", [])
    strong = any(float(h.get("confidence", 0)) >= 0.6 for h in hyps)
    if (not strong or len(evidence) < 5) and loops <= settings.max_investigation_loops and loops > 0:
        # loops was incremented -> do another evidence pass only if we haven't hit cap
        # Cap: total evidence passes = max_loops + 1
        passes = sum(1 for e in evidence if e.get("source") == "get_metrics")
        if passes <= settings.max_investigation_loops:
            return "collect"
    return "diagnose"


def _route_after_diagnosis(state: Dict[str, Any]) -> str:
    if state.get("escalated"):
        return "report"
    return "plan"


def _route_after_plan(state: Dict[str, Any]) -> str:
    if state.get("escalated") or not state.get("remediation"):
        return "report"
    return "approval"


def _route_after_approval(state: Dict[str, Any]) -> str:
    if state.get("approval_status") == "pending":
        return "pause"  # wait for human; graph ends
    if state.get("escalated"):
        return "report"
    return "execute"


def _route_after_verify(state: Dict[str, Any]) -> str:
    return "report"


def build_graph():
    g = StateGraph(IncidentState)
    g.add_node("intake", N.node_intake)
    g.add_node("classify", N.node_classify)
    g.add_node("collect", N.node_evidence)
    g.add_node("rag", N.node_rag)
    g.add_node("hypothesize", N.node_hypothesis)
    g.add_node("evaluate", N.node_eval)
    g.add_node("diagnose", N.node_root_cause)
    g.add_node("plan", N.node_remediation_plan)
    g.add_node("approval", N.node_approval)
    g.add_node("execute", N.node_execute)
    g.add_node("verify", N.node_verify)
    g.add_node("report", N.node_report)

    g.set_entry_point("intake")
    g.add_edge("intake", "classify")
    g.add_edge("classify", "collect")
    g.add_edge("collect", "rag")
    g.add_edge("rag", "hypothesize")
    g.add_edge("hypothesize", "evaluate")
    g.add_conditional_edges("evaluate", _route_after_eval, {"collect": "collect", "diagnose": "diagnose"})
    g.add_conditional_edges("diagnose", _route_after_diagnosis, {"report": "report", "plan": "plan"})
    g.add_conditional_edges("plan", _route_after_plan, {"report": "report", "approval": "approval"})
    g.add_conditional_edges("approval", _route_after_approval, {"pause": END, "execute": "execute", "report": "report"})
    g.add_edge("execute", "verify")
    g.add_conditional_edges("verify", _route_after_verify, {"report": "report"})
    g.add_edge("report", END)
    return g.compile()


_compiled = None


def get_graph():
    global _compiled
    if _compiled is None:
        _compiled = build_graph()
    return _compiled


def investigate(incident: Incident) -> Dict[str, Any]:
    """Run the graph until pause (awaiting approval) or completion. Persists incident + report."""
    t0 = time.monotonic()
    initial: Dict[str, Any] = {
        "incident_id": incident.id,
        "title": incident.title,
        "description": incident.description,
        "service": incident.service,
        "scenario": incident.scenario,
    }
    result = get_graph().invoke(initial)
    duration_s = time.monotonic() - t0
    try:
        from ..observability.metrics import observe_investigation
        observe_investigation(result.get("status", "unknown"), duration_s)
    except Exception:
        pass
    # Persist
    status_raw = result.get("status", "investigating")
    try:
        incident.status = IncidentStatus(status_raw)
    except ValueError:
        incident.status = IncidentStatus.INVESTIGATING
    if result.get("classification"):
        try:
            incident.severity = result["classification"].get("severity")
            from ..models import Severity
            if isinstance(incident.severity, str):
                incident.severity = Severity(incident.severity)
        except Exception:
            pass
    if result.get("report"):
        from ..models import IncidentReport
        try:
            incident.report = IncidentReport.model_validate(result["report"])
        except Exception:
            pass
    elif status_raw == "awaiting_approval":
        # Synthesize a partial report so status/report endpoints and resume work while paused.
        try:
            partial = N.node_report(result)  # type: ignore[arg-type]
            from ..models import IncidentReport
            incident.report = IncidentReport.model_validate(partial["report"])
            result["report"] = partial["report"]
        except Exception:
            pass
    db.save_incident(incident)
    db.append_event(incident.id, "workflow", f"Investigation {status_raw} in {duration_s:.1f}s")
    return result


def resume_after_approval(incident_id: str) -> Dict[str, Any]:
    """Continue workflow after approval granted: execute -> verify -> report."""
    incident = db.get_incident(incident_id)
    if not incident:
        raise ValueError("incident not found")
    pending = db.get_pending_approval(incident_id)
    # Reconstruct minimal state from persisted report/timeline + simulator
    from ..simulator.scenarios import Simulator
    svc = Simulator.get(incident_id)
    scenario = incident.scenario
    # Re-run diagnose/plan deterministically from stored report if present
    if incident.report and incident.report.remediation:
        remediation = incident.report.remediation.model_dump()
    else:
        # Re-derive plan quickly
        tmp: Dict[str, Any] = {"incident_id": incident_id, "title": incident.title, "description": incident.description,
                               "service": incident.service, "scenario": scenario,
                               "diagnosis": incident.report.diagnosis if incident.report and incident.report.diagnosis else incident.description,
                               "escalated": False}
        nxt = N.node_remediation_plan(tmp)
        remediation = nxt.get("remediation")
    state: Dict[str, Any] = {
        "incident_id": incident_id, "title": incident.title, "description": incident.description,
        "service": incident.service, "scenario": scenario,
        "diagnosis": incident.report.diagnosis if incident.report else "",
        "root_cause": incident.report.root_cause if incident.report else "",
        "confidence": incident.report.confidence if incident.report else 0.7,
        "evidence": [e.model_dump() for e in incident.report.evidence] if incident.report else [],
        "hypotheses": [h.model_dump() for h in incident.report.hypotheses] if incident.report else [],
        "tool_calls": [t.model_dump() for t in incident.report.tool_calls] if incident.report else [],
        "classification": incident.report.classification.model_dump() if incident.report and incident.report.classification else {},
        "remediation": remediation, "approval_status": "approved", "escalated": False,
    }
    ex = N.node_execute(state)
    state.update(ex)
    if not state.get("escalated"):
        state["status"] = "verifying"
        state.update(N.node_verify(state))
    rep = N.node_report(state)
    state.update(rep)
    try:
        incident.status = IncidentStatus(state.get("status", "resolved"))
    except ValueError:
        incident.status = IncidentStatus.RESOLVED
    from ..models import IncidentReport
    incident.report = IncidentReport.model_validate(state["report"])
    db.save_incident(incident)
    db.append_event(incident_id, "workflow", f"Resumed after approval: {incident.status.value}")
    return state
