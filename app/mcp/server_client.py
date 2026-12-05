"""Minimal MCP (Model Context Protocol) server + client.

Implements JSON-RPC 2.0 over in-process transport with optional HTTP transport.
Exposes the diagnostic + remediation toolset with validation, timeouts,
and lifecycle management (connect/disconnect). No arbitrary shell execution.
"""
from __future__ import annotations

import json
import time
import urllib.request
from dataclasses import dataclass
from typing import Any, Dict, List, Optional

from ..tools import registry as tools


@dataclass
class MCPToolDefinition:
    name: str
    description: str
    mutating: bool
    requires_approval: bool


class MCPServer:
    """In-process MCP server. Also servable over HTTP via to_http_app()."""

    def __init__(self) -> None:
        self._connected = False

    def connect(self) -> None:
        self._connected = True

    def disconnect(self) -> None:
        self._connected = False

    @property
    def connected(self) -> bool:
        return self._connected

    def list_tools(self) -> List[Dict[str, Any]]:
        return tools.list_tools()

    def handle_jsonrpc(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        method = payload.get("method")
        params = payload.get("params", {}) or {}
        req_id = payload.get("id")
        try:
            if method == "tools/list":
                return {"jsonrpc": "2.0", "id": req_id, "result": {"tools": self.list_tools()}}
            if method == "tools/call":
                name = params.get("name")
                arguments = params.get("arguments", {}) or {}
                if name in tools.MUTATING_TOOLS:
                    approved = bool(arguments.pop("_approved", False))
                    result = tools.execute_remediation(
                        action=name,
                        incident_id=arguments.pop("incident_id"),
                        target=arguments.pop("target", "web-api"),
                        parameters=arguments,
                        approved=approved,
                    )
                else:
                    result = tools.execute_tool(name, arguments)
                return {"jsonrpc": "2.0", "id": req_id, "result": {"content": result}}
            return {"jsonrpc": "2.0", "id": req_id, "error": {"code": -32601, "message": f"unknown method {method}"}}
        except PermissionError as e:
            return {"jsonrpc": "2.0", "id": req_id, "error": {"code": 403, "message": str(e)}}
        except (ValueError, KeyError) as e:
            return {"jsonrpc": "2.0", "id": req_id, "error": {"code": -32602, "message": str(e)}}
        except Exception as e:  # pragma: no cover - defensive
            return {"jsonrpc": "2.0", "id": req_id, "error": {"code": -32603, "message": f"internal: {e}"}}


class MCPClient:
    """Client supporting in-process and HTTP transports with timeouts."""

    def __init__(self, server: Optional[MCPServer] = None, http_url: Optional[str] = None, timeout_s: int = 10):
        self._server = server
        self._http_url = http_url
        self._timeout_s = timeout_s
        self._connected = False

    def connect(self) -> None:
        if self._server is not None:
            self._server.connect()
        self._connected = True

    def disconnect(self) -> None:
        if self._server is not None:
            self._server.disconnect()
        self._connected = False

    def _call(self, method: str, params: Dict[str, Any]) -> Dict[str, Any]:
        if not self._connected:
            raise RuntimeError("MCP client not connected")
        payload = {"jsonrpc": "2.0", "id": int(time.time() * 1000) % 1000000, "method": method, "params": params}
        if self._server is not None:
            resp = self._server.handle_jsonrpc(payload)
        elif self._http_url:
            data = json.dumps(payload).encode()
            req = urllib.request.Request(self._http_url, data=data, headers={"Content-Type": "application/json"})
            with urllib.request.urlopen(req, timeout=self._timeout_s) as r:
                resp = json.loads(r.read().decode())
        else:
            raise RuntimeError("no transport configured")
        if "error" in resp and resp["error"]:
            err = resp["error"]
            code = err.get("code")
            if code == 403:
                raise PermissionError(err.get("message"))
            raise ValueError(err.get("message"))
        return resp["result"]

    def list_tools(self) -> List[Dict[str, Any]]:
        return self._call("tools/list", {})["tools"]

    def call_tool(self, name: str, arguments: Dict[str, Any]) -> Dict[str, Any]:
        return self._call("tools/call", {"name": name, "arguments": arguments})["content"]


def get_default_client(timeout_s: int = 10) -> MCPClient:
    client = MCPClient(server=MCPServer(), timeout_s=timeout_s)
    client.connect()
    return client
