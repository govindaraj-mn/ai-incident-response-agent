# Memory Pressure Runbook

Tags: memory_pressure

## Symptoms
- Memory utilization above 90%, frequent GC pauses, heap warnings.
- Rising latency and modest error growth.
- Logs mention heap usage, GC collections, unbounded cache growth.

## Diagnosis
1. `get_metrics` memory_percent and p99 latency.
2. `get_logs` for heap/GC/cache messages.
3. `get_k8s_status` for OOMKilled history.
4. Distinguish leak (steady growth) from spike (sudden jump after deploy).

## Remediation
- `run_recovery_procedure` with procedure "flush session cache" (approved) to relieve leak.
- `restart_service` as temporary relief if heap is exhausted.
- Long-term: fix unbounded cache; add memory limits.

## Verification
- memory_percent below 70%, GC pauses normal, latency <300ms.

## Escalation
- Escalate if OOMKills continue after cache flush + restart.
