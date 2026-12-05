# Security

## Model

- **Diagnostic tools** (read-only): no approval needed.
- **Mutating tools** (`restart_service rollback_deployment scale_workload run_recovery_procedure`): require explicit human approval via `POST /incidents/{id}/approve`, except when `AUTO_APPROVE_REMEDIATION=true` (never enable in production).
- Approval records persisted; every execution audit-logged with idempotency key.

## Controls

1. Input validation (Pydantic + `validate_incident_input` length/charset checks).
2. Tool allowlist: unknown tools rejected; no shell/command execution tool exists and must never be added as an agent tool.
3. Least privilege: simulator-only by default (`SIMULATION_MODE=true`); no real infra credentials in code.
4. Timeouts (`TOOL_TIMEOUT_S`, `LLM_TIMEOUT_S`), retries bounded, tool budget (`MAX_TOOL_CALLS`), loop bound (`MAX_INVESTIGATION_LOOPS`).
5. Prompt-injection defense: logs/runbooks treated as untrusted; `sanitize_untrusted` redacts instruction-like lines and truncates.
6. Auth: `REQUIRE_AUTH=true` + `API_KEY` enforces `X-API-Key` header. Enable for any non-local deployment.
7. Secrets via env (`.env` never committed; only `.env.example` is tracked).
8. Audit: `events` timeline + `approvals` + `actions` tables; Prometheus counters for tool outcomes/failures.

## Limitations (must read)

- Simulator remediation only affects local in-memory state — safe by design, but also means **local success does not prove production readiness**.
- Deterministic LLM fallback is rule-based; with `GOOGLE_API_KEY` unset, diagnoses come from evidence keyword rules (still evidence-gated, but less nuanced).
- Auth is a shared API key, not RBAC. Production needs OAuth2/OIDC + per-action roles + TLS + network policy.
- SQLite is single-node; production needs Postgres + migrations + backups.
- No secrets manager integration; use vault/secret-store in production.
