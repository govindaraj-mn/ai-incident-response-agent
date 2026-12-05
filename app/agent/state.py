"""LangGraph state schema for incident investigation."""
from __future__ import annotations

from typing import Any, Dict, List, Optional
from typing_extensions import TypedDict


class IncidentState(TypedDict, total=False):
    incident_id: str
    title: str
    description: str
    service: str
    scenario: str
    classification: Dict[str, Any]
    evidence: List[Dict[str, Any]]
    runbooks: List[Dict[str, Any]]
    hypotheses: List[Dict[str, Any]]
    tool_calls: List[Dict[str, Any]]
    loops: int
    diagnosis: str
    root_cause: str
    confidence: float
    remediation: Optional[Dict[str, Any]]
    approval_status: str  # pending|approved|rejected|not_required|none
    execution_result: Optional[Dict[str, Any]]
    verification: Optional[Dict[str, Any]]
    status: str
    escalated: bool
    escalation_reason: str
    errors: List[str]
    #report: Optional[Dict[str, Any]]
