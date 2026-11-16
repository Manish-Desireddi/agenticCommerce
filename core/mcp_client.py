"""
core/mcp_client.py

Pillar 3: Standards-Compliant Model Context Protocol (MCP) Client.
Provides high-level async interface to discover and invoke tools,
prompts, and resources over JSON-RPC 2.0 with persistent connection pooling.
"""

from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional
import httpx
from core.mcp_server import mcp_server

logger = logging.getLogger(__name__)


class MCPClient:
    """
    Client interface for interacting with MCP JSON-RPC 2.0 servers.
    Supports in-memory direct transport as well as remote HTTP/JSON-RPC transport
    with persistent connection pooling across application lifespan.
    """

    def __init__(self, endpoint_url: Optional[str] = None):
        self.endpoint_url = endpoint_url
        self._request_counter = 0
        self._http_client: Optional[httpx.AsyncClient] = None

    def _next_id(self) -> int:
        self._request_counter += 1
        return self._request_counter

    async def initialize_client(self) -> None:
        """Initializes persistent connection pool on FastAPI startup."""
        if self._http_client is None or self._http_client.is_closed:
            self._http_client = httpx.AsyncClient(
                timeout=10.0,
                limits=httpx.Limits(max_keepalive_connections=20, max_connections=50)
            )

    async def close(self) -> None:
        """Gracefully closes persistent connection pool on FastAPI shutdown."""
        if self._http_client is not None and not self._http_client.is_closed:
            await self._http_client.aclose()
            self._http_client = None

    async def send_rpc(
        self,
        method: str,
        params: Optional[Dict[str, Any]] = None,
        caller_context: Optional[Dict[str, Any]] = None,
        auth_token: Optional[str] = None
    ) -> Dict[str, Any]:
        """Dispatch a JSON-RPC 2.0 request and parse the response."""
        req_id = self._next_id()
        payload = {
            "jsonrpc": "2.0",
            "id": req_id,
            "method": method,
            "params": params or {}
        }

        if self.endpoint_url:
            if self._http_client is None or self._http_client.is_closed:
                await self.initialize_client()
            headers = {}
            if auth_token:
                headers["Authorization"] = f"Bearer {auth_token}"
            res = await self._http_client.post(self.endpoint_url, json=payload, headers=headers)
            res.raise_for_status()
            data = res.json()
        else:
            data = await mcp_server.handle_request(payload, caller_context=caller_context)

        if "error" in data:
            err = data["error"]
            raise RuntimeError(f"MCP RPC Error [{err.get('code')}]: {err.get('message')}")

        return data.get("result", {})

    async def initialize(
        self,
        caller_context: Optional[Dict[str, Any]] = None,
        auth_token: Optional[str] = None
    ) -> Dict[str, Any]:
        return await self.send_rpc("initialize", caller_context=caller_context, auth_token=auth_token)

    async def list_tools(
        self,
        caller_context: Optional[Dict[str, Any]] = None,
        auth_token: Optional[str] = None
    ) -> List[Dict[str, Any]]:
        res = await self.send_rpc("tools/list", caller_context=caller_context, auth_token=auth_token)
        return res.get("tools", [])

    async def list_tool_specs(
        self,
        caller_context: Optional[Dict[str, Any]] = None,
        auth_token: Optional[str] = None
    ) -> List[Dict[str, Any]]:
        """Fetch declarative ToolSpecs containing inputSchema, outputSchema, and preconditions."""
        return await self.list_tools(caller_context=caller_context, auth_token=auth_token)

    async def call_tool(
        self,
        name: str,
        arguments: Dict[str, Any],
        caller_context: Optional[Dict[str, Any]] = None,
        auth_token: Optional[str] = None
    ) -> Any:
        res = await self.send_rpc(
            "tools/call",
            {"name": name, "arguments": arguments},
            caller_context=caller_context,
            auth_token=auth_token
        )
        return res

    async def list_prompts(
        self,
        caller_context: Optional[Dict[str, Any]] = None,
        auth_token: Optional[str] = None
    ) -> List[Dict[str, Any]]:
        res = await self.send_rpc("prompts/list", caller_context=caller_context, auth_token=auth_token)
        return res.get("prompts", [])

    async def get_prompt(
        self,
        name: str,
        caller_context: Optional[Dict[str, Any]] = None,
        auth_token: Optional[str] = None
    ) -> Dict[str, Any]:
        return await self.send_rpc("prompts/get", {"name": name}, caller_context=caller_context, auth_token=auth_token)

    async def list_resources(
        self,
        caller_context: Optional[Dict[str, Any]] = None,
        auth_token: Optional[str] = None
    ) -> List[Dict[str, Any]]:
        res = await self.send_rpc("resources/list", caller_context=caller_context, auth_token=auth_token)
        return res.get("resources", [])

    async def read_resource(
        self,
        uri: str,
        caller_context: Optional[Dict[str, Any]] = None,
        auth_token: Optional[str] = None
    ) -> Dict[str, Any]:
        return await self.send_rpc("resources/read", {"uri": uri}, caller_context=caller_context, auth_token=auth_token)


# Default local client instance
mcp_client = MCPClient()
