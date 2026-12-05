# API examples

Base: `http://localhost:8000`

## Submit incidents (one per scenario)

```bash
for S in high_cpu app_crash http_5xx memory_pressure pod_crashloop failed_deployment db_connectivity high_latency; do
  echo "== $S"
  curl -s -X POST localhost:8000/incidents -H 'Content-Type: application/json' -d "{\"title\":\"demo $S\",\"description\":\"demo trigger for $S\",\"scenario\":\"$S\"}"
  echo
done
```

Realistic bodies:

```bash
# failed deployment
curl -s -X POST localhost:8000/incidents -H 'Content-Type: application/json' -d '{
  "title": "Canary v1.5.0 elevated 5xx",
  "description": "v1.5.0 canary 8.9% 5xx KeyError ranking_v2, stable v1.4.2 healthy",
  "scenario": "failed_deployment"}'

# db outage
curl -s -X POST localhost:8000/incidents -H 'Content-Type: application/json' -d '{
  "title": "Database connectivity failure",
  "description": "connection refused postgres:5432, pool exhausted, p99 2500ms",
  "scenario": "db_connectivity"}'
```

## Approve / reject

```bash
curl -s -X POST localhost:8000/incidents/<ID>/approve -H 'Content-Type: application/json' -d '{"approved": true, "approved_by": "oncall", "reason": "verified diagnosis"}'
curl -s -X POST localhost:8000/incidents/<ID>/approve -H 'Content-Type: application/json' -d '{"approved": false, "approved_by": "oncall", "reason": "too risky"}'
```

## Reports / eval

```bash
curl -s localhost:8000/incidents/<ID>/report | python3 -m json.tool
python -m app.eval.framework | python3 -m json.tool | head -n 60
```
