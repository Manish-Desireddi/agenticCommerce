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
        # A fixed delay races the broker's subscription handshake; republish until the subscriber has the reply.
        for _ in range(40):
            await asyncio.sleep(0.1)
            await redis_bus.publish(channel, {"status": "A2A_SUCCESS", "correlation_id": correlation_id})

    async def receive_reply():
        async with redis_bus.broadcast.subscribe(channel) as subscriber:
            async for event in subscriber:
                raw = event.message
                reply = json.loads(raw) if isinstance(raw, str) else raw
                return json.loads(reply) if isinstance(reply, str) else reply

    # broadcaster 0.3.1's Redis listener can park itself if listen() returns before the first SUBSCRIBE lands;
    # a fresh subscription re-arms it, so retry on a short deadline instead of waiting on one handle.
    publisher = asyncio.create_task(publish_reply())
    response = None
    try:
        for _ in range(5):
            try:
                response = await asyncio.wait_for(receive_reply(), timeout=2)
                break
            except asyncio.TimeoutError:
                continue
    finally:
        publisher.cancel()

    assert response is not None
    assert response['status'] == 'A2A_SUCCESS'
    assert response['correlation_id'] == correlation_id


