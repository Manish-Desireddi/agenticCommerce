"""
api/v1/endpoints/mcp.py

FastAPI endpoint mounting the Model Context Protocol (MCP) JSON-RPC 2.0 server.
Exposes POST /api/v1/mcp/rpc for tool calls, prompt discovery, and resource inspection.
"""

from typing import Any, Dict
from fastapi import APIRouter, Request, Depends, status
from fastapi.responses import JSONResponse
from core.mcp_server import mcp_server
from core.security import get_verified_caller, AuthenticatedIdentity

router = APIRouter()


@router.post("/rpc", summary="Model Context Protocol (MCP) JSON-RPC 2.0 Endpoint")
async def handle_mcp_rpc(
    request: Request,
    caller: AuthenticatedIdentity = Depends(get_verified_caller)
) -> JSONResponse:
    """
    Standards-compliant JSON-RPC 2.0 endpoint for Model Context Protocol.
    Supports tools/list, tools/call, prompts/list, prompts/get, resources/list, resources/read.
    Strictly authenticated and scoped to caller tenant claims.
    """
    try:
        body = await request.json()
    except Exception:
        return JSONResponse(
            status_code=status.HTTP_400_BAD_REQUEST,
            content={
                "jsonrpc": "2.0",
                "id": None,
                "error": {
                    "code": -32700,
                    "message": "Parse error: Invalid JSON payload."
                }
            }
        )

    caller_context = {
        "user_id": caller.sub,
        "email": caller.email,
        "role": caller.role,
        "tier": caller.tier,
    }
    response = await mcp_server.handle_request(body, caller_context=caller_context)
    return JSONResponse(content=response)
