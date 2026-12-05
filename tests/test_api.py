from fastapi.testclient import TestClient

from app.api.app import app
from app.simulator.scenarios import Simulator

client = TestClient(app)


def test_health_ready():
    assert client.get("/health").status_code == 200
    r = client.get("/ready")
    assert r.status_code == 200
    assert r.json()["ready"] is True


def test_create_incident_validation():
    r = client.post("/incidents", json={"title": "x", "description": "y"})
    assert r.status_code == 422


def test_full_incident_lifecycle():
    Simulator.reset()
    r = client.post("/incidents", json={
        "title": "High CPU utilization on web-api",
        "description": "CPU 94% sustained, autoscaler warnings, queue depth growing",
        "service": "web-api",
        "scenario": "high_cpu",
    })
    assert r.status_code == 200, r.text
    iid = r.json()["id"]
    assert r.json()["status"] == "awaiting_approval"

    s = client.get(f"/incidents/{iid}/status")
    assert s.json()["awaiting_approval"] is True

    rep = client.get(f"/incidents/{iid}/report")
    # Report exists even while awaiting approval (partial)
    assert rep.status_code == 200

    a = client.post(f"/incidents/{iid}/approve", json={"approved": True, "approved_by": "tester", "reason": "ok"})
    assert a.status_code == 200, a.text
    assert a.json()["status"] == "resolved"

    rep2 = client.get(f"/incidents/{iid}/report")
    assert rep2.json()["status"] == "resolved"
    assert len(rep2.json()["evidence"]) >= 5


def test_reject_escalates():
    r = client.post("/incidents", json={
        "title": "Memory pressure warning",
        "description": "heap 93% gc thrashing session cache growth",
        "scenario": "memory_pressure",
    })
    iid = r.json()["id"]
    d = client.post(f"/incidents/{iid}/approve", json={"approved": False, "approved_by": "tester", "reason": "risky"})
    assert d.json()["status"] == "escalated"


def test_metrics_endpoint():
    assert client.get("/metrics").status_code == 200
