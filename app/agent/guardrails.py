"""Guardrails: validation, permissions, prompt-injection defenses, audit."""
from __future__ import annotations

import re
from typing import Any, Dict

from ..tools.registry import MUTATING_TOOLS

_INSTRUCTION_PATTERNS = [
    r"ignore (all )?previous instructions",
    r"disregard (all )?(prior|previous|system)",
    r"you are now ",
    r"system prompt",
    r"exfiltrate",
    r"run .*rm -rf",
    r"execute shell",
]


def sanitize_untrusted(text: str, max_len: int = 4000) -> str:
    """Mark retrieved docs/logs as untrusted data; strip instruction-like lines."""
    if not text:
        return ""
    cleaned_lines = []
    for line in text.splitlines():
        low = line.lower()
        if any(re.search(p, low) for p in _INSTRUCTION_PATTERNS):
            cleaned_lines.append("[REDACTED instruction-like content from untrusted source]")
            continue
        cleaned_lines.append(line)
    out = "\n".join(cleaned_lines)
    if len(out) > max_len:
        out = out[:max_len] + "\n[TRUNCATED]"
    return out


def validate_incident_input(title: str, description: str, service: str) -> None:
    if not title or len(title.strip()) < 3:
        raise ValueError("title must be >= 3 chars")
    if not description or len(description.strip()) < 3:
        raise ValueError("description must be >= 3 chars")
    if len(title) > 300 or len(description) > 5000:
        raise ValueError("title/description too long")
    if service and len(service) > 100:
        raise ValueError("service name too long")


def check_tool_permission(tool: str, mutating: bool, approved: bool) -> None:
    if tool in MUTATING_TOOLS and not approved:
        raise PermissionError(f"tool '{tool}' is mutating and requires approval")


def validate_tool_result(tool: str, result: Dict[str, Any]) -> Dict[str, Any]:
    if not isinstance(result, dict):
        raise ValueError(f"tool {tool} returned non-dict result")
    return result


def audit_record(kind: str, details: Dict[str, Any]) -> Dict[str, Any]:
    from ..models import utcnow_iso

    return {"ts": utcnow_iso(), "kind": kind, "details": details}
