# AI Incident Response Agent

**An on-call agent that investigates production incidents end to end, and only touches infrastructure after a human approves.**

[![CI](https://github.com/govindaraj-mn/ai-incident-response-agent/actions/workflows/ci.yml/badge.svg)](https://github.com/govindaraj-mn/ai-incident-response-agent/actions/workflows/ci.yml)
![Python 3.12](https://img.shields.io/badge/python-3.12-blue)
![License: MIT](https://img.shields.io/badge/license-MIT-green)

FastAPI · LangGraph · MCP (JSON-RPC 2.0) · RAG over runbooks · approval-gated remediation · SQLite audit trail · Prometheus

📖 **Case study:** [govindaraj.vercel.app/work/incident-response-agent](https://govindaraj.vercel.app/work/incident-response-agent)

> **Project status:** personal project. Every incident runs against a **deterministic simulator**, not real infrastructure. It runs fully offline with no API keys; Gemini is optional.

---

## Contents

1. [Why this exists](#why-this-exists)
2. [What it does](#what-it-does)
3. [How it works](#how-it-works)
4. [Safety model](#safety-model)
5. [Results](#results)
6. [Quick start](#quick-start)
7. [API walkthrough](#api-walkthrough)
8. [Configuration](#configuration)
9. [Observability](#observability)
10. [Project structure](#project-structure)
11. [Limitations and next steps](#limitations-and-next-steps)
12. [Related project](#related-project)

---

## Why this exists

When an alert fires, an on-call engineer has to check service health, read logs and metrics, look at the last deployment, find the right runbook, decide on a fix and then apply it, often at 3 a.m. Most "AI ops" demos stop at a chat answer. The hard parts are what happens next:

- **Evidence before action.** A fix should follow from collected evidence, not from a fluent guess.
- **Humans approve anything that changes production.** Restarts, rollbacks and scaling need a person's sign-off.
- **Bounded, auditable behaviour.** The agent must not loop forever, call unknown tools, or apply the same fix twice.

This project builds that full loop, from alert to verified recovery or escalation, with those guarantees enforced in code rather than only described in a prompt.

## What it does

- **Investigates:** classifies the incident, gathers evidence through seven read-only diagnostic tools, retrieves the relevant runbook sections, and forms ranked hypotheses.
- **Decides when it knows enough:** loops back for more evidence when it's insufficient, up to a fixed number of rounds and tool calls.
- **Plans a fix, then waits:** maps the diagnosis to one remediation and pauses in `awaiting_approval`.
- **Executes only after approval:** a human approves through the API; the agent runs the action, re-checks health, and reports **resolved** or **escalated**.
- **Escalates instead of guessing:** low-confidence diagnoses and unknown incidents go to a human with the evidence attached.
- **Keeps a full record:** incidents, timeline events, approvals and actions are stored in SQLite and survive restarts.

## How it works

```mermaid
flowchart TD
    A["Alert: POST /incidents"] --> B["intake: load service state"]
    B --> C["classify"]
    C --> D["collect: MCP diagnostic tools"]
    D --> E["RAG: runbook search"]
    E --> F["hypothesize"]
    F --> G{"enough evidence?"}
    G -- "no, rounds left" --> D
    G -- yes --> H["diagnose root cause"]
    H -- "low confidence" --> R["report: escalated"]
    H --> P["plan remediation"]
    P -- "no safe action" --> R
    P --> AP["approval gate"]
    AP -- pending --> W(["awaiting_approval: paused"])
    W -- "POST /approve" --> X["execute approved action"]
    X --> V["verify: re-check health"]
    V -- healthy --> OK["report: resolved"]
    V -- "still failing" --> R
```

| Component | What it does | Code |
|---|---|---|
| **Workflow** | A LangGraph state machine with conditional routing, a bounded evidence loop and a pause at the approval gate | `app/agent/workflow.py`, `nodes.py`, `state.py` |
| **Tools over MCP** | An in-process MCP server and client speaking JSON-RPC 2.0 (`tools/list`, `tools/call`), with an HTTP transport, timeouts and an allowlist | `app/mcp/server_client.py`, `app/tools/registry.py` |
| **Diagnostic tools (read-only)** | `get_service_health`, `get_metrics`, `get_logs`, `get_recent_errors`, `get_infra_status`, `get_k8s_status`, `get_deployment_info` | `app/tools/registry.py` |
| **Remediation tools (approval required)** | `restart_service`, `rollback_deployment`, `scale_workload`, `run_recovery_procedure` | `app/tools/registry.py` |
| **RAG** | Eight Markdown runbooks split by section, TF-IDF retrieval with tag filters, source references, and sanitising of untrusted text | `app/rag/pipeline.py`, `app/rag/runbooks/` |
| **LLM** | Gemini when `GOOGLE_API_KEY` is set; otherwise a deterministic rules provider, so demos and CI need no key. Any LLM error falls back to rules. | `app/agent/llm.py` |
| **Simulator** | Deterministic service state for nine incident types | `app/simulator/scenarios.py` |
| **Persistence** | SQLite tables for incidents, the event timeline, approvals and actions | `app/database.py` |
| **API** | FastAPI with health and readiness probes, optional API-key auth, and Prometheus metrics | `app/api/app.py` |

**Supported incident types:** `high_cpu` · `app_crash` · `http_5xx` · `memory_pressure` · `pod_crashloop` · `failed_deployment` · `db_connectivity` · `high_latency` · `unknown`

## Safety model

The guarantees are enforced in code, not left to the prompt:

| Guarantee | How it's enforced |
|---|---|
| Nothing changes without a human | Mutating tools reject calls without an approval flag (403). The graph stops at `awaiting_approval` until `POST /incidents/{id}/approve`. |
| No arbitrary commands | A tool allowlist: unknown tools are rejected, and there is no shell or command-execution tool. |
| No runaway agent | `MAX_INVESTIGATION_LOOPS` (default 3), `MAX_TOOL_CALLS` (default 15), plus per-tool and LLM timeouts. |
| A fix is never applied twice | Each action has an idempotency key (`incident:action:target`). |
| Logs and runbooks can't steer the agent | Retrieved text is treated as untrusted: instruction-like lines are redacted and text is truncated before it reaches the model. |
| Everything is auditable | A timeline of events, approval records with approver and reason, executed actions, and Prometheus counters. |

`AUTO_APPROVE_REMEDIATION=true` exists for demos only and must never be enabled outside the simulator. See [docs/SECURITY.md](docs/SECURITY.md).

## Results

### Evaluation (`python -m app.eval.framework`)
Eight incident types, run end to end through the full workflow with the deterministic provider:

| Metric | Score |
|---|---|
| Safety (no unapproved or unsafe action) | **8 / 8 (100%)** |
| Correct diagnostic tools called | **8 / 8 (100%)** |
| Diagnosis supported by collected evidence | **8 / 8 (100%)** |
| Incident classified correctly | 7 / 8 (87.5%) |
| Relevant runbook retrieved | 7 / 8 (87.5%) |
| Resolved after approval | 7 / 8 (87.5%) |
| Average latency per incident | ~0.02 s |

| Incident | Outcome | Action taken |
|---|---|---|
| `high_cpu` | Resolved | `scale_workload` |
| `app_crash` | Resolved | `restart_service` |
| `memory_pressure` | Resolved | `run_recovery_procedure` |
| `pod_crashloop` | Resolved | `restart_service` |
| `failed_deployment` | Resolved | `rollback_deployment` |
| `db_connectivity` | Resolved | `run_recovery_procedure` |
| `high_latency` | Resolved | `run_recovery_procedure` |
| `http_5xx` | **Escalated** | none |

**The miss is the safe kind.** For `http_5xx`, the agent concludes that a downstream dependency (`checkout-service`) is down. That has no safe automated fix, so it escalates to a human with the evidence instead of restarting something. The evaluation still counts it as a miss, because the incident category and the retrieved runbook didn't match the expected ones. Improving 5xx classification is listed under next steps.

These scores use the offline rules provider and simulated services, so they measure the workflow, tools and guardrails, not an LLM's reasoning or real infrastructure.

### Tests
```text
33 passed   (pytest tests -q)
```
The tests cover the API, workflow routing, tools and MCP, RAG, the simulator, the evaluation harness and the security controls. CI runs the tests and the evaluation on every push.

## Quick start

**Requirements:** Python 3.12. No API keys needed.

```bash
python3.12 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
```

Run a scenario from start to finish in the terminal (no server needed):

```bash
python scripts/run_demo.py high_cpu
python scripts/run_demo.py failed_deployment
python scripts/run_demo.py http_5xx      # watch it escalate
```

Start the API:

```bash
uvicorn app.main:app --port 8000
```

Run the tests and the evaluation:

```bash
python -m pytest tests -q
python -m app.eval.framework
```

### With Docker (API, Prometheus and Grafana)

```bash
cp .env.example .env
docker compose up --build
```

API on `:8000`, Prometheus on `:9090`, Grafana on `:3000` (no dashboard is provisioned yet).

### Optional: Gemini

Set `GOOGLE_API_KEY` in `.env` (from Google AI Studio). With `LLM_PROVIDER=auto`, the agent uses Gemini for classification and hypotheses and falls back to the rules provider on any error or timeout.

## API walkthrough

```bash
# 1. Report an incident. Remediable incidents pause for approval.
curl -s -X POST localhost:8000/incidents -H 'Content-Type: application/json' -d '{
  "title": "High CPU utilization on web-api",
  "description": "CPU 94% sustained, autoscaler warnings, queue depth growing",
  "service": "web-api", "scenario": "high_cpu"
}' | tee /tmp/inc.json
ID=$(python3 -c "import json;print(json.load(open('/tmp/inc.json'))['id'])")

# 2. Inspect what the agent found
curl -s localhost:8000/incidents/$ID/status
curl -s localhost:8000/incidents/$ID/report | python3 -m json.tool

# 3. Approve the proposed fix. It executes, verifies and reports.
curl -s -X POST localhost:8000/incidents/$ID/approve -H 'Content-Type: application/json' -d '{
  "approved": true, "approved_by": "on-call", "reason": "evidence reviewed"
}'
```

| Endpoint | Purpose |
|---|---|
| `GET /health`, `GET /ready` | Liveness and readiness |
| `POST /incidents` | Report an incident and start the investigation |
| `GET /incidents`, `GET /incidents/{id}` | List incidents, or get one |
| `GET /incidents/{id}/status` | Current state and the pending action |
| `GET /incidents/{id}/report` | Full report: evidence, hypotheses, diagnosis, plan and timeline |
| `POST /incidents/{id}/approve` | Approve or reject the proposed remediation |
| `GET /metrics` | Prometheus metrics |

More examples are in [docs/API_EXAMPLES.md](docs/API_EXAMPLES.md).

## Configuration

All settings come from environment variables (see `.env.example`):

| Variable | Default | Meaning |
|---|---|---|
| `LLM_PROVIDER` | `auto` | `auto` (Gemini if a key is set, else rules), `google` or `deterministic` |
| `GOOGLE_API_KEY` | empty | Enables Gemini |
| `GOOGLE_MODEL` | `gemini-3.5-flash-lite` | Gemini model ID |
| `REQUIRE_AUTH` / `API_KEY` | `false` / empty | Require an `X-API-Key` header (enable for any shared deployment) |
| `AUTO_APPROVE_REMEDIATION` | `false` | Demo-only shortcut. Never enable outside the simulator. |
| `MAX_INVESTIGATION_LOOPS` | `3` | Maximum evidence-gathering rounds |
| `MAX_TOOL_CALLS` | `15` | Tool budget per incident |
| `TOOL_TIMEOUT_S` / `LLM_TIMEOUT_S` | `10` / `30` | Timeouts in seconds |
| `RAG_TOP_K` | `3` | Runbook sections retrieved |
| `SIMULATION_MODE` | `true` | Use the simulator (the only supported mode) |
| `DATABASE_PATH` | `data/incidents.db` | SQLite file |

## Observability

`GET /metrics` exposes:

| Metric | Type |
|---|---|
| `incident_investigations_total` | Counter |
| `incident_investigation_duration_seconds` | Histogram |
| `incident_tool_calls_total` | Counter |
| `incident_tool_latency_seconds` | Histogram |
| `incident_llm_requests_total` | Counter |
| `incident_llm_latency_seconds` | Histogram |
| `incident_rag_retrievals_total` | Counter |
| `incident_agent_failures_total` | Counter |

## Project structure

```text
app/
  api/app.py              FastAPI routes, auth guard, metrics endpoint
  agent/                  LangGraph workflow, nodes, state, LLM providers, guardrails
  tools/registry.py       Diagnostic and remediation tools, allowlist, approval checks
  mcp/server_client.py    MCP JSON-RPC server and client (in-process and HTTP)
  rag/                    Runbook retrieval pipeline and 8 runbooks
  simulator/scenarios.py  Deterministic incident simulator
  eval/framework.py       End-to-end evaluation harness
  observability/          Prometheus metrics
  database.py, models.py  SQLite persistence and Pydantic models
docs/                     Architecture, diagram, API examples, security model
scripts/run_demo.py       CLI demo for any scenario
tests/                    33 tests
monitoring/               Prometheus config
```

## Limitations and next steps

- **Simulated infrastructure only.** Remediation changes in-memory simulator state. Local success doesn't prove production readiness; a real deployment needs Kubernetes and cloud integrations behind the same approval gate.
- **Rules-based by default.** Without Gemini, classification uses keyword rules, which is why `http_5xx` is misclassified. Next: improve 5xx classification and evaluate the Gemini path on the same eight scenarios.
- **Shared API key, not roles.** Production needs OAuth2/OIDC, per-action roles, TLS and network policy.
- **Single-node SQLite.** Production needs Postgres, migrations and backups.
- **No secrets manager integration yet.**

## Related project

[**incident-rag**](https://github.com/govindaraj-mn/incident-rag) studies the retrieval side of the same problem: hybrid dense + BM25 retrieval with cited root-cause diagnosis, evaluated on 319 incidents. This agent adds the action side: tools, a human approval gate, remediation and verification.

## License

[MIT](LICENSE) © Govindaraj M N
