"""FastAPI application: health, incidents, approvals, reports, metrics."""
from __future__ import annotations

import logging
import time
from typing import Any, Dict, Optional

from fastapi import Depends, FastAPI, Header, HTTPException, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from .. import database as db
from ..agent.guardrails import validate_incident_input
from ..agent.workflow import investigate, resume_after_approval
from ..config import settings
from ..models import ApprovalDecision, Incident, IncidentCreate, IncidentStatus
from ..observability.metrics import metrics_payload
from ..simulator.scenarios import infer_scenario

log = logging.getLogger("incident-api")
logging.basicConfig(level=getattr(logging, settings.log_level.upper(), logging.INFO))

app = FastAPI(title="AI Incident Response Agent", version="1.0.0",
              description="Investigate, diagnose, and remediate incidents with evidence.")


def auth_guard(x_api_key: Optional[str] = Header(default=None, alias="X-API-Key")) -> None:
    if settings.require_auth:
        if not settings.api_key or x_api_key != settings.api_key:
            raise HTTPException(status_code=401, detail="unauthorized")


@app.get("/health")
def health() -> Dict[str, str]:
    return {"status": "ok", "env": settings.environment}


@app.get("/ready")
def ready() -> Dict[str, Any]:
    # Readiness: DB writable + runbooks loadable
    try:
        from ..rag import pipeline as rag
        n = rag.load_runbooks(settings.runbook_dir)
        return {"ready": True, "runbook_chunks": n, "simulation_mode": settings.simulation_mode}
    except Exception as e:
        raise HTTPException(status_code=503, detail=f"not ready: {e}")


class IncidentResponse(BaseModel):
    id: str
    status: str
    scenario: str
    severity: Optional[str] = None


@app.post("/incidents", response_model=IncidentResponse, dependencies=[Depends(auth_guard)])
def create_incident(payload: IncidentCreate) -> IncidentResponse:
    try:
        validate_incident_input(payload.title, payload.description, payload.service)
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))
    scenario = payload.scenario or infer_scenario(payload.title, payload.description)
    incident = Incident(title=payload.title.strip(), description=payload.description.strip(),
                        service=payload.service.strip() or "web-api", scenario=scenario)
    db.save_incident(incident)
    db.append_event(incident.id, "api", "Incident submitted via API", {"scenario": scenario})
    try:
        result = investigate(incident)
        status = result.get("status", incident.status.value)
    except Exception as e:  # pragma: no cover - defensive
        log.exception("investigation failed")
        from ..observability.metrics import observe_failure
        observe_failure("investigate")
        incident.status = IncidentStatus.FAILED
        db.save_incident(incident)
        raise HTTPException(status_code=500, detail=f"investigation failed: {e}")
    refreshed = db.get_incident(incident.id)
    final_status = refreshed.status.value if refreshed else status
    sev = refreshed.severity.value if refreshed and refreshed.severity else None
    return IncidentResponse(id=incident.id, status=final_status, scenario=scenario, severity=sev)


@app.get("/incidents", dependencies=[Depends(auth_guard)])
def list_incidents(limit: int = 20) -> Dict[str, Any]:
    items = db.list_incidents(limit=min(max(limit, 1), 100))
    return {"incidents": [{"id": i.id, "title": i.title, "status": i.status.value, "scenario": i.scenario,
                           "severity": i.severity.value if i.severity else None, "created_at": i.created_at} for i in items]}


@app.get("/incidents/{incident_id}", dependencies=[Depends(auth_guard)])
def get_incident(incident_id: str) -> Dict[str, Any]:
    inc = db.get_incident(incident_id)
    if not inc:
        raise HTTPException(status_code=404, detail="incident not found")
    return {"incident": inc.model_dump(), "timeline": db.get_timeline(incident_id)}


@app.get("/incidents/{incident_id}/status", dependencies=[Depends(auth_guard)])
def get_status(incident_id: str) -> Dict[str, Any]:
    inc = db.get_incident(incident_id)
    if not inc:
        raise HTTPException(status_code=404, detail="incident not found")
    pending = db.get_pending_approval(incident_id)
    return {"id": incident_id, "status": inc.status.value,
            "awaiting_approval": pending is not None,
            "pending_approval": pending}


@app.get("/incidents/{incident_id}/report", dependencies=[Depends(auth_guard)])
def get_report(incident_id: str) -> Dict[str, Any]:
    inc = db.get_incident(incident_id)
    if not inc:
        raise HTTPException(status_code=404, detail="incident not found")
    if not inc.report:
        raise HTTPException(status_code=409, detail="report not ready yet")
    return inc.report.model_dump()


@app.post("/incidents/{incident_id}/approve", dependencies=[Depends(auth_guard)])
def approve(incident_id: str, decision: ApprovalDecision) -> Dict[str, Any]:
    inc = db.get_incident(incident_id)
    if not inc:
        raise HTTPException(status_code=404, detail="incident not found")
    pending = db.get_pending_approval(incident_id)
    if not pending:
        raise HTTPException(status_code=409, detail="no pending approval for this incident")
    ok = db.decide_approval(incident_id, decision.approved, decision.approved_by, decision.reason)
    if not ok:
        raise HTTPException(status_code=409, detail="approval already decided")
    db.append_event(incident_id, "approval_decision",
                    f"{'Approved' if decision.approved else 'Rejected'} by {decision.approved_by}: {decision.reason}")
    if not decision.approved:
        inc.status = IncidentStatus.ESCALATED
        db.save_incident(inc)
        return {"id": incident_id, "status": "escalated", "approved": False}
    try:
        state = resume_after_approval(incident_id)
    except Exception as e:
        log.exception("resume failed")
        raise HTTPException(status_code=500, detail=f"remediation failed: {e}")
    return {"id": incident_id, "status": state.get("status"), "approved": True,
            "execution_result": state.get("execution_result"), "verification": state.get("verification")}


@app.get("/metrics")
def metrics() -> Response:
    data, ctype = metrics_payload()
    return Response(content=data, media_type=ctype)


@app.exception_handler(Exception)
async def unhandled(request, exc: Exception):  # type: ignore[no-untyped-def]
    if isinstance(exc, HTTPException):
        return JSONResponse(status_code=exc.status_code, content={"detail": exc.detail})
    log.exception("unhandled error")
    return JSONResponse(status_code=500, content={"detail": "internal error"})
