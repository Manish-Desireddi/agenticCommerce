import asyncio
import json
import secrets
import time
from typing import Any, Dict, Optional
from fastapi import APIRouter, Depends, HTTPException, Query, Request, Security, status
from fastapi.responses import StreamingResponse
from fastapi.security import HTTPAuthorizationCredentials
from core.redis_bus import redis_bus
from core.redis_client import get_async_redis_client, get_sync_redis_client
from core.security import (
    AuthenticatedIdentity,
    get_current_identity,
    get_verified_caller,
    http_bearer_scheme,
    verify_token_string,
)

router = APIRouter()


@router.post("/ticket", summary="Issue Single-Use SSE Stream Ticket")
async def issue_stream_ticket(
    caller: AuthenticatedIdentity = Depends(get_verified_caller)
) -> Dict[str, Any]:
    """
    Issues a cryptographically random, single-use, 60-second opaque ticket
    for authenticating Server-Sent Events (SSE) connections.
    Prevents leaking raw Bearer JWTs in URL query strings.
    """
    ticket = f"tkt_{secrets.token_urlsafe(24)}"
    user_id = caller.user_id or caller.sub

    stored = False
    try:
        redis_client = await get_async_redis_client()
        if redis_client:
            await redis_client.set(f"sse_ticket:{ticket}", user_id, ex=60)
            stored = True
    except Exception:
        pass

    if not stored:
        try:
            sync_client = get_sync_redis_client()
            if sync_client:
                sync_client.set(f"sse_ticket:{ticket}", user_id, ex=60)
                stored = True
        except Exception:
            pass

    if not stored:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Distributed SSE ticket store unavailable"
        )

    return {
        "ticket": ticket,
        "expires_in": 60,
        "user_id": user_id
    }


async def event_generator(request: Request, user_id: str):
    channel_name = f"a2a:telemetry:{user_id}"
    stream_key = f"a2a:telemetry_stream:{user_id}"

    # 1. Initial Handshake Event (unnamed standard SSE data: frame for native onmessage capture)
    handshake_payload = {
        "event": "swarm.handshake",
        "type": "swarm.handshake",
        "timestamp": time.time(),
        "status": "connected",
        "bus": channel_name,
        "protocol": "A2A-v1",
        "user_id": user_id,
    }
    yield f"data: {json.dumps(handshake_payload)}\n\n"

    # 2. Replay last 20 entries from a2a:telemetry_stream:{user_id} if available
    try:
        await redis_bus.connect()
        if redis_bus._redis_client:
            history = await redis_bus._redis_client.xrevrange(stream_key, max="+", min="-", count=20)
            if history:
                # Replay oldest-to-newest
                for msg_id, data in reversed(history):
                    raw = data.get("payload") if isinstance(data, dict) else None
                    if raw:
                        yield f"data: {raw}\n\n"
                    elif data:
                        yield f"data: {json.dumps(data)}\n\n"
    except Exception:
        # Non-fatal replay error; continue to live stream
        pass

    # 3. Stream live pub/sub messages with resilient reconnect loop & 15-second heartbeat
    while not await request.is_disconnected():
        try:
            if not redis_bus.connected:
                await redis_bus.connect()

            async with redis_bus.broadcast.subscribe(channel_name) as subscriber:
                iter_sub = subscriber.__aiter__()
                while not await request.is_disconnected():
                    try:
                        event = await asyncio.wait_for(iter_sub.__anext__(), timeout=15.0)
                        yield f"data: {event.message}\n\n"
                    except asyncio.TimeoutError:
                        # 15s heartbeat as standard data: frame
                        heartbeat_data = {
                            "event": "telemetry.heartbeat",
                            "type": "heartbeat",
                            "timestamp": time.time(),
                            "status": "alive"
                        }
                        yield f"data: {json.dumps(heartbeat_data)}\n\n"
        except asyncio.CancelledError:
            break
        except Exception as e:
            # Resilient pause: do NOT break out of stream, keep alive and retry
            keepalive_err = {
                "event": "telemetry.status",
                "type": "warning",
                "message": f"Telemetry reconnecting: {str(e)[:50]}",
                "timestamp": time.time()
            }
            yield f"data: {json.dumps(keepalive_err)}\n\n"
            await asyncio.sleep(3.0)


@router.get("/a2a")
async def a2a_stream(
    request: Request,
    ticket: Optional[str] = Query(None),
    token: Optional[str] = Query(None),
    credentials: Optional[HTTPAuthorizationCredentials] = Security(http_bearer_scheme)
):
    # Reject token in query string if provided as a string by the caller
    if token and not hasattr(token, "default"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Bearer token in URL query string is forbidden for security. Use POST /api/v1/stream/ticket to obtain an opaque ticket.",
        )

    caller: Optional[AuthenticatedIdentity] = None

    if isinstance(credentials, HTTPAuthorizationCredentials) and credentials.credentials:
        caller = await get_current_identity(credentials=credentials)
    elif ticket:
        # Single-use ticket consumption
        ticket_uid: Optional[str] = None
        try:
            redis_client = await get_async_redis_client()
            if redis_client:
                ticket_key = f"sse_ticket:{ticket}"
                raw = await redis_client.get(ticket_key)
                if raw:
                    await redis_client.delete(ticket_key)
                    ticket_uid = raw.decode("utf-8") if isinstance(raw, bytes) else str(raw)
        except Exception:
            pass

        if not ticket_uid:
            try:
                sync_client = get_sync_redis_client()
                if sync_client:
                    ticket_key = f"sse_ticket:{ticket}"
                    raw = sync_client.get(ticket_key)
                    if raw:
                        sync_client.delete(ticket_key)
                        ticket_uid = raw.decode("utf-8") if isinstance(raw, bytes) else str(raw)
            except Exception:
                pass

        if ticket_uid:
            caller = AuthenticatedIdentity(
                user_id=ticket_uid,
                sub=ticket_uid,
                email=f"{ticket_uid}@agentic-commerce.internal",
                tier="standard",
                role="shopper"
            )
        else:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid, expired, or previously consumed stream ticket",
                headers={"WWW-Authenticate": "Bearer"},
            )

    if not caller or not caller.sub:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required for telemetry stream",
            headers={"WWW-Authenticate": "Bearer"},
        )

    headers = {
        "Cache-Control": "no-cache, no-transform",
        "Connection": "keep-alive",
        "X-Accel-Buffering": "no"
    }
    return StreamingResponse(
        event_generator(request, caller.sub),
        media_type="text/event-stream",
        headers=headers
    )
