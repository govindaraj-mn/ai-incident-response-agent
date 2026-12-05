# Kubernetes Pod CrashLoop Runbook

Tags: pod_crashloop

## Symptoms
- One or more pods CrashLoopBackOff while others serve traffic (degraded, not fully down).
- Error rate partial (e.g. 30-70%), liveness probe failures.
- Logs show per-pod config errors (e.g. REDIS_URL missing on one pod).

## Diagnosis
1. `get_k8s_status` to identify which pods crash and restart counts.
2. `get_logs` for per-pod config validation errors.
3. Compare healthy vs crashing pod env/config.
4. Unlike app_crash (all pods down), here the service is partially available.

## Remediation
- Fix pod-specific config then `restart_service`.
- If caused by bad rollout, `rollback_deployment`.
- Requires approval; validate target pod/deployment.

## Verification
- All pods Running, restarts stop increasing, error rate <1%.

## Escalation
- Escalate if crash spreads to all pods.
