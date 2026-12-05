# Application Crash Runbook

Tags: app_crash

## Symptoms
- Service reports unhealthy; request rate near zero; error rate ~100%.
- Pods in CrashLoopBackOff with repeated restarts.
- Logs show startup exception then container exit code 1.

## Diagnosis
1. `get_service_health` confirms healthy=false.
2. `get_logs` look for startup stack trace (e.g. NullPointer in AuthMiddleware, missing env var).
3. `get_k8s_status` confirms restarts and CrashLoopBackOff.
4. `get_deployment_info` check whether crash started with a new version.

## Remediation
- If config/env is missing: fix config then `restart_service` (medium risk, requires approval).
- If crash started with new version: `rollback_deployment` to previous stable.
- Never assume a restart fixes a deterministic startup crash without evidence; verify.

## Verification
- `get_service_health` healthy=true, pods Running, error rate <1%.

## Escalation
- Escalate if restart fails or crash recurs within minutes.
