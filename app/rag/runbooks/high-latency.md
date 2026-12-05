# High Latency Runbook

Tags: high_latency

## Symptoms
- p99 latency far above SLO (e.g. >2000ms) while p50 normal; error rate low.
- Logs point to slow queries (e.g. orders JOIN avg 1900ms, missing index).
- CPU/memory normal; cache hit rate normal; DB is bottleneck.

## Diagnosis
1. `get_metrics` p99 vs baseline.
2. `get_logs` for slow-query warnings and missing-index hints.
3. `get_infra_status` to confirm DB reachable (distinguish from db_connectivity outage).
4. `get_recent_errors` should show few errors (latency, not errors).

## Remediation
- `run_recovery_procedure` with "create index on orders.created_at" (approved).
- `scale_workload` gives only marginal relief for a missing index.
- Long-term: query optimization and read replicas.

## Verification
- p99 latency <500ms sustained.

## Escalation
- Escalate to DBA if index creation does not help or locks tables.
