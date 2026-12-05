from app.agent.guardrails import check_tool_permission, validate_incident_input
from app.tools import registry as tools
import pytest


def test_input_validation():
    with pytest.raises(ValueError):
        validate_incident_input("x", "ok description", "web-api")
    validate_incident_input("High CPU alert", "cpu 94% for 10 minutes", "web-api")


def test_diagnostic_vs_mutating_separation():
    assert tools.MUTATING_TOOLS.isdisjoint(tools.DIAGNOSTIC_TOOLS)
    with pytest.raises(PermissionError):
        check_tool_permission("restart_service", True, False)


def test_remediation_not_allowed_arbitrary():
    from app.simulator.scenarios import Simulator
    Simulator.load("sec1", "high_cpu")
    with pytest.raises(ValueError):
        tools.execute_remediation("rm_rf_root", "sec1", "web-api", {}, approved=True)


def test_tool_budget_enforced():
    from app import database as db
    from app.agent import nodes as N
    from app.mcp.server_client import MCPClient, MCPServer
    from app.models import Incident
    from app.simulator.scenarios import Simulator
    Simulator.load("budget1", "high_cpu")
    client = MCPClient(server=MCPServer())
    client.connect()
    try:
        state = {"tool_calls": [{"tool": "x"}] * 100}
        with pytest.raises(RuntimeError):
            N._call_tool_guarded(client, "get_metrics", {"incident_id": "budget1"}, state)
    finally:
        client.disconnect()
