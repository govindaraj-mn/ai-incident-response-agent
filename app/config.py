"""Central configuration via environment variables."""
from __future__ import annotations

import os
from dataclasses import dataclass, field

from dotenv import load_dotenv

load_dotenv()


def _get(name: str, default: str = "") -> str:
    return os.environ.get(name, default)


def _get_int(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, str(default)))
    except ValueError:
        return default


def _get_float(name: str, default: float) -> float:
    try:
        return float(os.environ.get(name, str(default)))
    except ValueError:
        return default


@dataclass
class Settings:
    app_name: str = "ai-incident-response-agent"
    environment: str = field(default_factory=lambda: _get("APP_ENV", "local"))
    log_level: str = field(default_factory=lambda: _get("LOG_LEVEL", "INFO"))
    database_path: str = field(default_factory=lambda: _get("DATABASE_PATH", "data/incidents.db"))
    api_key: str = field(default_factory=lambda: _get("API_KEY", ""))
    require_auth: bool = field(default_factory=lambda: _get("REQUIRE_AUTH", "false").lower() == "true")
    simulation_mode: bool = field(default_factory=lambda: _get("SIMULATION_MODE", "true").lower() != "false")

    # LLM
    llm_provider: str = field(default_factory=lambda: _get("LLM_PROVIDER", "auto"))  # auto|google|deterministic
    google_api_key: str = field(default_factory=lambda: _get("GOOGLE_API_KEY", ""))
    google_model: str = field(default_factory=lambda: _get("GOOGLE_MODEL", "gemini-3.5-flash-lite"))
    llm_timeout_s: int = field(default_factory=lambda: _get_int("LLM_TIMEOUT_S", 30))
    llm_max_retries: int = field(default_factory=lambda: _get_int("LLM_MAX_RETRIES", 2))

    # Safety
    max_tool_calls: int = field(default_factory=lambda: _get_int("MAX_TOOL_CALLS", 15))
    max_investigation_loops: int = field(default_factory=lambda: _get_int("MAX_INVESTIGATION_LOOPS", 3))
    tool_timeout_s: int = field(default_factory=lambda: _get_int("TOOL_TIMEOUT_S", 10))
    auto_approve_remediation: bool = field(
        default_factory=lambda: _get("AUTO_APPROVE_REMEDIATION", "false").lower() == "true"
    )

    # RAG
    runbook_dir: str = field(default_factory=lambda: _get("RUNBOOK_DIR", "app/rag/runbooks"))
    rag_top_k: int = field(default_factory=lambda: _get_int("RAG_TOP_K", 3))


settings = Settings()
