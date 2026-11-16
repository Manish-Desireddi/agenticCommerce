import os
import logging
from typing import Optional
from core.config import settings

logger = logging.getLogger(__name__)

_sync_redis_client = None
_async_redis_client = None


async def get_async_redis_client():
    """
    Returns a shared non-blocking redis.asyncio client with connection pooling and fast socket timeouts.
    """
    global _async_redis_client
    if _async_redis_client is not None:
        return _async_redis_client

    redis_url = getattr(settings, 'redis_url', os.environ.get('REDIS_URL', ''))
    if not redis_url:
        return None

    if "upstash.io" in redis_url and redis_url.startswith("redis://"):
        redis_url = redis_url.replace("redis://", "rediss://", 1)

    try:
        import redis.asyncio as aioredis
        pool = aioredis.ConnectionPool.from_url(
            redis_url,
            max_connections=20,
            socket_connect_timeout=2.0,
            socket_timeout=2.0,
            socket_keepalive=True,
            retry_on_timeout=True,
            health_check_interval=30,
            decode_responses=True
        )
        _async_redis_client = aioredis.Redis(connection_pool=pool)
        return _async_redis_client
    except Exception as e:
        logger.warning(f"Failed to create async redis pool: {e}")
        return None


def get_sync_redis_client():
    """
    Returns an active synchronous Redis client connected to distributed Upstash Redis.
    Raises ConnectionError if Redis is offline or unreachable to enforce strict zero-mock policy.
    """
    global _sync_redis_client
    if _sync_redis_client is not None:
        return _sync_redis_client

    redis_url = getattr(settings, 'redis_url', os.environ.get('REDIS_URL', ''))
    if not redis_url:
        raise ConnectionError("REDIS_URL is not configured for Upstash Redis.")

    if "upstash.io" in redis_url and redis_url.startswith("redis://"):
        redis_url = redis_url.replace("redis://", "rediss://", 1)

    try:
        import redis
        client = redis.from_url(
            redis_url,
            socket_connect_timeout=2.0,
            socket_timeout=2.0,
            socket_keepalive=True,
            retry_on_timeout=True,
            health_check_interval=30,
            decode_responses=True
        )
        client.ping()
        _sync_redis_client = client
        return _sync_redis_client
    except Exception as e:
        logger.error(f"Failed to connect to distributed Upstash Redis: {e}")
        _sync_redis_client = None
        raise ConnectionError(f"Upstash Redis unreachable: {e}") from e
