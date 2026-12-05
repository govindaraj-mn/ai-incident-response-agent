# Failed Deployment Runbook

Tags: failed_deployment

## Symptoms
- Errors spike correlated with a new version rollout (canary).
- Deployment status shows Progressing/canary; stable version still serves most traffic.
- Errors reference new code paths (e.g. KeyError ranking_v2 in v1.5.0).

## Diagnosis
1. `get_deployment_info` to confirm canary version and rollout status.
2. `get_recent_errors` to confirm errors come from canary version.
3. `get_metrics` compare canary vs baseline error rates.
4. Do NOT confuse with downstream dependency outage (http_5xx): check error messages for version strings.

## Remediation
- Preferred: `rollback_deployment` to previous stable version (high impact, requires approval).
- Alternative: halt canary and scale stable replicas.
- Never restart alone; the bad code will crash again.

## Verification
- Version reverts to previous stable; error rate <1%.

## Escalation
- Escalate to release owner if rollback fails.
