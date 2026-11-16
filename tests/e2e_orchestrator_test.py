import json
import pytest
import asyncio
from agents.base import AgentTask








@pytest.mark.asyncio
async def test_a2a_pubsub_correlation_delay():
    from core.redis_bus import redis_bus
    
    await redis_bus.connect()
    correlation_id = "test_corr_123"
    channel = f"a2a:reply:{correlation_id}"
    
    async def publish_reply():
        await asyncio.sleep(0.05)
        await redis_bus.publish(channel, {"status": "A2A_SUCCESS", "correlation_id": correlation_id})
    
    asyncio.create_task(publish_reply())
    
    response = None
    async with redis_bus.broadcast.subscribe(channel) as subscriber:
        async for event in subscriber:
            raw = event.message
            response = json.loads(raw) if isinstance(raw, str) else raw
            if isinstance(response, str):
                response = json.loads(response)
            break
    
    assert response is not None
    assert response['status'] == 'A2A_SUCCESS'
    assert response['correlation_id'] == correlation_id


