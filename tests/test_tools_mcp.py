import pytest

from app.mcp.server_client import MCPClient, MCPServer
from app.simulator.scenarios import Simulator
from app.tools import registry as tools


def test_diagnostic_tools_read_state():
    Simulator.load("t1", "high_cpu")
    out = tools.execute_tool("get_metrics", {"incident_id": "t1"})
    assert out["cpu_percent"] > 85
    logs = tools.execute_tool("get_logs", {"incident_id": "t1"})
    assert len(logs["logs"]) > 0


def test_unknown_tool_rejected():
    with pytest.raises(ValueError):
        tools.execute_tool("delete_everything", {"incident_id": "x"})


def test_mutating_requires_approval():
    Simulator.load("t2", "app_crash")
    with pytest.raises(PermissionError):
        tools.execute_tool("restart_service", {"incident_id": "t2"})
    with pytest.raises(PermissionError):
        tools.execute_remediation("restart_service", "t2", "web-api", {}, approved=False)
    ok = tools.execute_remediation("restart_service", "t2", "web-api", {}, approved=True)
    assert ok["ok"] is True


def test_no_shell_tool_exposed():
    names = {t["name"] for t in tools.list_tools()}
    assert "exec_shell" not in names
    assert "run_command" not in names
    assert names.issuperset({"get_metrics", "get_logs", "restart_service"})


def test_mcp_roundtrip():
    Simulator.load("m1", "db_connectivity")
    server = MCPServer()
    client = MCPClient(server=server)
    client.connect()
    try:
        listed = client.list_tools()
        assert any(t["name"] == "get_metrics" for t in listed)
        res = client.call_tool("get_infra_status", {"incident_id": "m1"})
        assert res["db_reachable"] is False
        # mutating via MCP without approval flag -> 403
        with pytest.raises(PermissionError):
            client.call_tool("restart_service", {"incident_id": "m1", "target": "web-api"})
        res2 = client.call_tool("restart_service", {"incident_id": "m1", "target": "web-api", "_approved": True})
        assert res2["ok"] in (True, False)
    finally:
        client.disconnect()


def test_mcp_requires_connection():
    client = MCPClient(server=MCPServer())
    with pytest.raises(RuntimeError):
        client.list_tools()
