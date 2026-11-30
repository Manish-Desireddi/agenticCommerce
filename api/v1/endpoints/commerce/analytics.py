"""Commerce API: analytics."""
from typing import Optional
from fastapi import APIRouter, Depends
from core.security import (
    get_optional_identity,
    AuthenticatedIdentity,
)

from .schemas import AnalyticsEventRequest

router = APIRouter()


@router.post("/analytics", summary="Ingest Client Telemetry Event")
async def ingest_analytics_event(
    req: AnalyticsEventRequest,
    identity: Optional[AuthenticatedIdentity] = Depends(get_optional_identity)
):
    """
    Asynchronously logs GDPR-compliant client telemetry and emits to Redis message bus.
    """
    import time
    from datetime import datetime, timezone
    user_id = identity.sub if identity else "anonymous"
    from core.telemetry import log_debug_telemetry
    log_debug_telemetry("client_analytics_event", {
        "event": req.event,
        "user_id": user_id,
        "properties": req.properties
    })
    
    # Also forward to a2a:telemetry stream
    try:
        from core.redis_bus import redis_bus
        await redis_bus.publish("a2a:telemetry", {
            "id": f"event_{int(time.time()*1000)}",
            "from": "storefront",
            "to": "orchestrator",
            "method": req.event,
            "status": "LOGGED",
            "time": datetime.now(timezone.utc).strftime("%H:%M:%S"),
            "event": "client_event",
            "properties": req.properties
        })
    except Exception:
        pass

    return {"status": "accepted", "event": req.event}
