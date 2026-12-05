# Elevated HTTP 5xx Runbook

Tags: http_5xx

## Symptoms
- Error rate above 5% dominated by 502/503 from downstream dependency.
- Local health checks pass; local CPU/memory normal.
- Logs reference upstream dependency (e.g. checkout-service 502 Bad Gateway).

## Diagnosis
1. `get_recent_errors` to classify error types (502/503 vs local 500).
2. `get_logs` to confirm upstream hostnames.
3. `get_metrics` to confirm local resources are not saturated.
4. Distinguish from failed_deployment: canary errors reference the local new version, dependency errors reference an external service.

## Remediation
- No local restart fixes a downstream outage. Options: failover, circuit breaker, or `scale_workload` to absorb retries.
- `run_recovery_procedure` with failover procedure only if approved.
- Communicate dependency status; do not roll back a healthy local deployment.

## Verification
- Error rate returns below 1% once dependency recovers; confirm via `get_recent_errors`.

## Escalation
- Escalate to dependency owner if errors persist >15 min.
