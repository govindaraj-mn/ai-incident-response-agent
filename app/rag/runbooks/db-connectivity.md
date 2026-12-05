# Database Connectivity Runbook

Tags: db_connectivity

## Symptoms
- High error rate (often >15%) with DB connection refused/timeout messages.
- p99 latency very high due to connection timeouts; pool exhausted.
- `get_infra_status` shows db_reachable=false.

## Diagnosis
1. `get_infra_status` for db_reachable and db_latency.
2. `get_logs` for "connection refused postgres" and pool exhaustion.
3. `get_recent_errors` for DBConnectionError counts.
4. Rule out app bug: if only some queries fail, suspect slow query (see high_latency), not connectivity.

## Remediation
- `run_recovery_procedure` with procedure "restore postgres network access" (security group revert). Requires approval.
- Do NOT restart the app as first action; connections will still fail.
- Validate firewall/security-group change window.

## Verification
- db_reachable=true, db_latency <50ms, error rate <1%.

## Escalation
- Escalate to DBA/networking if DB host itself is down.
