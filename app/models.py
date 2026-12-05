"""Pydantic models shared across API, agent, persistence."""
from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Any, Dict, List, Literal, Optional
from uuid import uuid4

from pydantic import BaseModel, Field


def utcnow_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


class Severity(str, Enum):
    CRITICAL = "critical"
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"


class IncidentStatus(str, Enum):
    RECEIVED = "received"
    INVESTIGATING = "investigating"
    AWAITING_APPROVAL = "awaiting_approval"
    REMEDIATING = "remediating"
    VERIFYING = "verifying"
    RESOLVED = "resolved"
    ESCALATED = "escalated"
    FAILED = "failed"


class IncidentCreate(BaseModel):
    title: str = Field(min_length=3, max_length=300)
    description: str = Field(min_length=3, max_length=5000)
    service: str = Field(default="web-api", max_length=100)
    scenario: Optional[str] = Field(
        default=None,
        description="Simulator scenario id. If omitted, inferred from title/description.",
    )
    metadata: Dict[str, Any] = Field(default_factory=dict)


class Classification(BaseModel):
    category: str
    severity: Severity
    confidence: float = Field(ge=0.0, le=1.0)
    reasoning: str


class EvidenceItem(BaseModel):
    source: str  # e.g. "metrics", "logs", "k8s", "runbook:high-cpu"
    tool: str
    content: Dict[str, Any]
    collected_at: str = Field(default_factory=utcnow_iso)
    verified: bool = True  # False for hypotheses/assumptions


class Hypothesis(BaseModel):
    id: str = Field(default_factory=lambda: uuid4().hex[:8])
    statement: str
    confidence: float = Field(ge=0.0, le=1.0)
    supporting_evidence: List[str] = Field(default_factory=list)
    status: Literal["proposed", "supported", "refuted", "unverifiable"] = "proposed"


class RemediationAction(BaseModel):
    action: str  # restart_service | rollback_deployment | scale_workload | run_recovery_procedure
    target: str
    parameters: Dict[str, Any] = Field(default_factory=dict)
    impact: str = ""
    requires_approval: bool = True
    risk_level: Literal["low", "medium", "high"] = "medium"


class ApprovalRequest(BaseModel):
    incident_id: str
    action: RemediationAction
    requested_at: str = Field(default_factory=utcnow_iso)
    status: Literal["pending", "approved", "rejected", "expired"] = "pending"


class ApprovalDecision(BaseModel):
    approved: bool
    approved_by: str = "operator"
    reason: str = ""


class ToolCallRecord(BaseModel):
    tool: str
    args: Dict[str, Any] = Field(default_factory=dict)
    result: Optional[Dict[str, Any]] = None
    error: Optional[str] = None
    duration_ms: int = 0
    approved: bool = True


class IncidentReport(BaseModel):
    incident_id: str
    title: str
    status: IncidentStatus
    classification: Optional[Classification] = None
    diagnosis: str = ""
    root_cause: str = ""
    confidence: float = 0.0
    evidence: List[EvidenceItem] = Field(default_factory=list)
    hypotheses: List[Hypothesis] = Field(default_factory=list)
    tool_calls: List[ToolCallRecord] = Field(default_factory=list)
    remediation: Optional[RemediationAction] = None
    remediation_result: Optional[Dict[str, Any]] = None
    verification: Optional[Dict[str, Any]] = None
    timeline: List[Dict[str, Any]] = Field(default_factory=list)
    unresolved_risks: List[str] = Field(default_factory=list)
    sources: List[str] = Field(default_factory=list)
    generated_at: str = Field(default_factory=utcnow_iso)


class Incident(BaseModel):
    id: str = Field(default_factory=lambda: uuid4().hex[:12])
    title: str
    description: str
    service: str = "web-api"
    scenario: str = "unknown"
    status: IncidentStatus = IncidentStatus.RECEIVED
    severity: Optional[Severity] = None
    created_at: str = Field(default_factory=utcnow_iso)
    updated_at: str = Field(default_factory=utcnow_iso)
    report: Optional[IncidentReport] = None
