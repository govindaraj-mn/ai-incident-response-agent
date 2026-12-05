# Architecture

```
Alert -> FastAPI -> LangGraph workflow -> MCP tools -> Simulator
                          |-> RAG runbooks (TF-IDF)
                          |-> LLM (Google GenAI or deterministic fallback)
                          |-> SQLite (incidents/events/approvals/actions)
                          |-> Prometheus metrics
Remediation --approval--> execute --> verify --> report / escalate
```

## LangGraph nodes

`intake -> classify -> collect -> rag -> hypothesize -> evaluate
  --(insufficient & loops<max)--> collect
  --(else)--> diagnose -> plan -> approval --(pending)--> END(pause)
  approval --(approved)--> execute -> verify -> report -> END
  diagnose/plan --(escalate)--> report -> END`

- Conditional routing skips unnecessary nodes (e.g. dependency-outage goes diagnose->escalate without remediation).
- Bounded loops: `MAX_INVESTIGATION_LOOPS` (default 3), tool budget `MAX_TOOL_CALLS` (default 15).
- Approval pause: graph ends with `awaiting_approval`; `POST /approve` resumes via `resume_after_approval`.
- Idempotency: `actions.idempotency_key = incident:action:target` prevents duplicate remediation.

## MCP

- `MCPServer.handle_jsonrpc` implements `tools/list` + `tools/call` (JSON-RPC 2.0).
- `MCPClient` supports in-process + HTTP transports with connect/disconnect lifecycle and timeouts.
- Mutating tools require `_approved=true`; otherwise 403. No shell execution tool exists.

## RAG

- Markdown runbooks chunked by `##` sections; TF-IDF vectors + cosine-ish scoring; tag-based metadata filtering; source refs (`runbook:<file>`).
- Retrieved text sanitized (instruction-like lines redacted) and marked `advisory` — never treated as ground truth.

## LLM

- `LLM_PROVIDER=auto`: Google GenAI if `GOOGLE_API_KEY` set, else deterministic rules.
- Deterministic provider classifies/hypothesizes from evidence keywords so offline demos + CI work.
- Google path falls back to rules on any error/timeout; retries + timeout configurable.

## Persistence

SQLite tables: `incidents report_json`, `events` timeline, `approvals`, `actions` (idempotency).
Recovery: incident + timeline + pending approval survive restarts; resume re-derives plan and continues.
