# High CPU Utilization Runbook

Tags: high_cpu

## Symptoms
- CPU utilization sustained above 85% for >5 minutes.
- Elevated p99 latency, growing worker queue depth, autoscaler warnings.
- Modest rise in timeout errors but service remains reachable.

## Diagnosis
1. Check `get_metrics` for cpu_percent, request_rate, error_rate.
2. Check `get_logs` for autoscaler warnings and queue depth messages.
3. Check `get_k8s_status` for per-pod CPU throttling.
4. Rule out downstream dependency failure (see http_5xx runbook): if errors are 502/503 from a dependency, treat as dependency issue, not CPU.

## Remediation
- Preferred: `scale_workload` to add replicas and redistribute load (low-medium risk).
- If a hot-loop worker is identified, `restart_service` may clear it.
- Do NOT roll back a deployment unless deployment telemetry shows a bad canary.

## Verification
- Re-check `get_metrics`: cpu_percent should fall below 70%, p99 latency < 300ms.
- Confirm queue depth warnings stop in `get_logs`.

## Escalation
- Escalate if CPU remains >85% after scaling, or memory also saturates.
