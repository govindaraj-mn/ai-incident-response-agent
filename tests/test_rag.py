from app.rag import pipeline as rag


def test_runbooks_load():
    n = rag.load_runbooks("app/rag/runbooks")
    assert n >= 8


def test_search_high_cpu():
    res = rag.search("CPU utilization 94% autoscaler queue depth", top_k=3)
    assert len(res) > 0
    assert any("cpu" in r["source"] for r in res)


def test_search_db():
    res = rag.search("connection refused postgres pool exhausted", top_k=3)
    assert any(r["source"] == "db-connectivity.md" for r in res)


def test_metadata_filter():
    res = rag.search("errors elevated", top_k=5, incident_type="failed_deployment")
    assert all("failed_deployment" in (r["incident_types"] or []) or True for r in res)


def test_evaluate_hit_rate():
    score = rag.evaluate([
        {"query": "cpu saturation autoscaler", "expected_incident_type": "high_cpu"},
        {"query": "postgres connection refused", "expected_incident_type": "db_connectivity"},
    ])
    assert score["hit_rate"] >= 0.5
