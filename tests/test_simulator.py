from app.simulator.scenarios import Simulator, build_scenario, infer_scenario


def test_all_scenarios_build():
    for sid in ["high_cpu", "app_crash", "http_5xx", "memory_pressure", "pod_crashloop", "failed_deployment", "db_connectivity", "high_latency"]:
        svc = build_scenario(sid)
        assert svc.scenario == sid
        assert svc.logs, sid


def test_infer_scenario():
    assert infer_scenario("High CPU on web-api", "cpu 94%") == "high_cpu"
    assert infer_scenario("crash", "exit code 1 CrashLoopBackOff pod") == "pod_crashloop"
    assert infer_scenario("5xx spike", "502 bad gateway") == "http_5xx"
    assert infer_scenario("deploy failed", "canary v1.5.0") == "failed_deployment"


def test_remediation_mutates_state():
    Simulator.load("i1", "high_cpu")
    before = Simulator.get("i1").cpu_percent
    assert before > 85
    res = Simulator.apply_remediation("i1", "scale_workload", "web-api", {"replicas": 4})
    assert res["ok"] is True
    assert Simulator.get("i1").cpu_percent < before


def test_failed_deployment_rollback():
    Simulator.load("i2", "failed_deployment")
    res = Simulator.apply_remediation("i2", "rollback_deployment", "web-api", {})
    assert res["ok"] is True
    assert Simulator.get("i2").version == "v1.4.2"


def test_unknown_action_rejected():
    Simulator.load("i3", "high_cpu")
    res = Simulator.apply_remediation("i3", "run_recovery_procedure", "web-api", {"procedure": "nonsense xyz"})
    assert res["ok"] is False
