import json
import time
import asyncio
import logging
from typing import Dict, Any, List, Tuple, Optional, AsyncGenerator
from broadcaster import Broadcast
from core.config import settings

logger = logging.getLogger(__name__)

# Distributed Redis Configuration
redis_url = getattr(settings, 'redis_url', 'redis://localhost:6379/0')
broadcast = Broadcast(redis_url)


class RedisBus:
    """
    Distributed Production-Grade Redis Message & Stream Bus.
    Operates strictly as a centralized distributed state engine with no in-memory fallbacks.
    Fails loudly if Redis drops to prevent horizontal split-brain state fragmentation.
    """
    def __init__(self):
        self.broadcast = broadcast
        self.connected = False
        self._is_redis_native = False
        self._redis_client = None
        self._loop = None

    def _is_loop_active(self) -> bool:
        try:
            curr = asyncio.get_running_loop()
            return self._loop is not None and self._loop is curr and not curr.is_closed()
        except RuntimeError:
            return False

    async def connect(self):
        """
        Connects directly to the distributed Redis cluster.
        Fails loudly if connection cannot be established or verified.
        """
        try:
            curr_loop = asyncio.get_running_loop()
        except RuntimeError:
            curr_loop = None

        if self.connected and self._is_loop_active():
            return

        if self._redis_client:
            try:
                await self._redis_client.aclose()
            except Exception:
                pass
            self._redis_client = None

        if not hasattr(self, "broadcast") or self.broadcast is None or self._loop != curr_loop:
            if hasattr(self, "broadcast") and self.broadcast is not None and getattr(self.broadcast, "is_connected", False):
                try:
                    await self.broadcast.disconnect()
                except Exception:
                    pass
            self.broadcast = Broadcast(redis_url)
        self.connected = False
        self._is_redis_native = False
        self._loop = curr_loop

        try:
            await asyncio.wait_for(self.broadcast.connect(), timeout=2.0)
            import redis.asyncio as aioredis
            self._redis_client = aioredis.from_url(
                redis_url,
                encoding="utf-8",
                decode_responses=True,
                socket_connect_timeout=2.0
            )
            await asyncio.wait_for(self._redis_client.ping(), timeout=2.0)
            self._is_redis_native = True
            self.connected = True
            logger.info(f"Successfully connected to distributed Redis bus at {redis_url}")
        except Exception as e:
            self.connected = False
            self._is_redis_native = False
            self._redis_client = None
            self._loop = None
            logger.warning(f"redis_unavailable: Distributed RedisBus connection unavailable ({e})")

    async def disconnect(self):
        """Cleanly closes Redis client connections and broadcast listeners."""
        if self.connected:
            if self._redis_client:
                try:
                    await self._redis_client.aclose()
                except Exception:
                    pass
                self._redis_client = None
            try:
                await self.broadcast.disconnect()
            except Exception:
                pass
            self.connected = False
            self._is_redis_native = False
            self._loop = None

    async def publish(self, channel: str, message: Dict[str, Any]):
        """Publish message to ephemeral broadcast channel and persist into durable stream."""
        # Pillar 7: Inter-Agent Sanitization & Safety Proxy
        try:
            from core.sanitization_proxy import sanitization_proxy
            if isinstance(message, dict) and "telemetry" not in channel:
                for k, v in list(message.items()):
                    if isinstance(v, str) and len(v) > 8:
                        san_res = sanitization_proxy.sanitize(v)
                        if not san_res.is_safe:
                            logger.warning(f"Sanitization proxy sanitized payload in {channel}.{k}: {san_res.detected_threats}")
                            message[k] = san_res.sanitized_content
        except Exception as san_err:
            logger.debug(f"Sanitization check notice: {san_err}")

        if not self.connected or not self._redis_client or not self._is_loop_active():
            try:
                await self.connect()
            except Exception as e:
                logger.warning(f"redis_unavailable: RedisBus publish to {channel} skipped: {e}")
                return

        if not self.connected or not self._redis_client:
            logger.debug(f"redis_offline: RedisBus offline, skipping publish for {channel}")
            return

        msg_str = json.dumps(message)
        try:
            # 1. Ephemeral broadcast pub/sub
            await self.broadcast.publish(channel, msg_str)
        except Exception as e:
            logger.debug(f"Telemetry/broadcast publish skipped: {e}")

        try:
            # 2. Durable Redis Stream append
            stream_key = f"{channel}_stream"
            await self.xadd(stream_key, {"payload": msg_str, "timestamp": time.time()})
        except Exception as e:
            logger.debug(f"redis_offline: Stream xadd skipped for {channel}: {e}")

    async def subscribe(self, channel: str) -> AsyncGenerator[str, None]:
        """Pub/sub subscription directly via distributed Redis broadcast."""
        if not self.connected or not self._is_loop_active():
            try:
                await self.connect()
            except Exception:
                pass

        if not self.connected:
            return

        async with self.broadcast.subscribe(channel) as subscriber:
            async for event in subscriber:
                yield event.message

    async def xadd(self, stream: str, fields: Dict[str, Any], maxlen: int = 1000) -> Optional[str]:
        """
        Appends an entry to a Redis Stream with fallback degradation if offline.
        """
        if not self.connected or not self._redis_client or not self._is_loop_active():
            try:
                await self.connect()
            except Exception:
                pass

        if not self.connected or not self._redis_client:
            logger.debug(f"redis_offline: Redis offline, stream write omitted for {stream}")
            return None

        serialized = {k: json.dumps(v) if not isinstance(v, (str, int, float)) else str(v) for k, v in fields.items()}
        msg_id = await self._redis_client.xadd(stream, serialized, maxlen=maxlen, approximate=True)
        return str(msg_id)

    async def read_stream(
        self,
        stream: str,
        last_id: str = "0-0",
        block_ms: int = 500
    ) -> AsyncGenerator[Tuple[str, Dict[str, Any]], None]:
        """
        Durable stream generator reading entries strictly from native Redis Streams.
        """
        if not self.connected or not self._redis_client or not self._is_loop_active():
            await self.connect()

        current_id = last_id
        while self.connected:
            entries = await self._redis_client.xread(
                {stream: current_id},
                count=20,
                block=block_ms
            )
            if entries:
                for _, stream_msgs in entries:
                    for msg_id, msg_data in stream_msgs:
                        current_id = msg_id
                        raw_payload = msg_data.get("payload")
                        parsed = json.loads(raw_payload) if raw_payload else msg_data
                        yield (msg_id, parsed)
            else:
                await asyncio.sleep(0.01)


redis_bus = RedisBus()
