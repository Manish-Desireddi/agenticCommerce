import os
import json
import uuid
from collections import OrderedDict
from pydantic import BaseModel
from typing import Any, Dict, Optional, List
from core.config import settings
from core.redis_client import get_async_redis_client, get_sync_redis_client
from core.telemetry import log_debug_telemetry

# --- BOUNDED LRU STATE MANAGEMENT ---
_MAX_LOCAL_NEGO_CACHE = 128
_local_nego_cache: "OrderedDict[str, str]" = OrderedDict()


def _set_local_nego_cache(session_id: str, payload: str) -> None:
    _local_nego_cache[session_id] = payload
    _local_nego_cache.move_to_end(session_id)
    while len(_local_nego_cache) > _MAX_LOCAL_NEGO_CACHE:
        _local_nego_cache.popitem(last=False)


def _get_local_nego_cache(session_id: str) -> Optional[str]:
    if session_id in _local_nego_cache:
        _local_nego_cache.move_to_end(session_id)
        return _local_nego_cache[session_id]
    return None

class NegotiationState(BaseModel):
    session_id: str
    buyer_id: Optional[str] = "buyer"
    seller_id: Optional[str] = "merchant_platform"
    product_id: Optional[str] = ""
    history: List[Dict[str, Any]] = []
    status: str = "open"

async def asave_negotiation_state(state: NegotiationState) -> None:
    """Async non-blocking state save with O(1) bounded history [-10:]."""
    state.history = state.history[-10:]
    payload = state.model_dump_json()
    _set_local_nego_cache(state.session_id, payload)
    try:
        aredis = await get_async_redis_client()
        if aredis:
            await aredis.setex(f"nego:{state.session_id}", 3600, payload)
    except Exception as e:
        log_debug_telemetry("a2a_asave_warning", {"error": str(e), "session_id": state.session_id})

async def aget_negotiation_state(session_id: str) -> Optional[NegotiationState]:
    """Async non-blocking state retrieval."""
    local_data = _get_local_nego_cache(session_id)
    if local_data:
        try:
            raw_dict = json.loads(local_data)
            if "buyer_id" not in raw_dict and "user_id" in raw_dict:
                raw_dict["buyer_id"] = raw_dict["user_id"]
            if "seller_id" not in raw_dict:
                raw_dict["seller_id"] = "merchant_platform"
            return NegotiationState.model_validate(raw_dict)
        except Exception:
            pass

    try:
        aredis = await get_async_redis_client()
        data = None
        if aredis:
            data = await aredis.get(f"nego:{session_id}")
        if data:
            _set_local_nego_cache(session_id, data)
            raw_dict = json.loads(data)
            if "buyer_id" not in raw_dict and "user_id" in raw_dict:
                raw_dict["buyer_id"] = raw_dict["user_id"]
            if "seller_id" not in raw_dict:
                raw_dict["seller_id"] = "merchant_platform"
            return NegotiationState.model_validate(raw_dict)
    except Exception as e:
        log_debug_telemetry("a2a_aget_warning", {"error": str(e), "session_id": session_id})
    return None


def save_negotiation_state(state: NegotiationState) -> None:
    """Sync wrapper ensuring bounded history [-10:] and non-blocking fallback."""
    state.history = state.history[-10:]
    payload = state.model_dump_json()
    _set_local_nego_cache(state.session_id, payload)
    try:
        import threading
        sredis = get_sync_redis_client()
        if sredis:
            threading.Thread(target=sredis.setex, args=(f"nego:{state.session_id}", 3600, payload), daemon=True).start()
    except Exception:
        pass


def get_negotiation_state(session_id: str) -> Optional[NegotiationState]:
    local_data = _get_local_nego_cache(session_id)
    if local_data:
        try:
            raw_dict = json.loads(local_data)
            if "buyer_id" not in raw_dict and "user_id" in raw_dict:
                raw_dict["buyer_id"] = raw_dict["user_id"]
            if "seller_id" not in raw_dict:
                raw_dict["seller_id"] = "merchant_platform"
            return NegotiationState.model_validate(raw_dict)
        except Exception:
            pass

    try:
        sredis = get_sync_redis_client()
        data = None
        if sredis:
            data = sredis.get(f"nego:{session_id}")
        if data:
            _set_local_nego_cache(session_id, data)
            raw_dict = json.loads(data)
            if "buyer_id" not in raw_dict and "user_id" in raw_dict:
                raw_dict["buyer_id"] = raw_dict["user_id"]
            if "seller_id" not in raw_dict:
                raw_dict["seller_id"] = "merchant_platform"
            return NegotiationState.model_validate(raw_dict)
    except Exception:
        pass
    return None

# --- JSON-RPC 2.0 PROTOCOL ---
class JsonRpcRequest(BaseModel):
    jsonrpc: str = "2.0"
    method: str
    params: Dict[str, Any]
    id: str

class JsonRpcResponse(BaseModel):
    jsonrpc: str = "2.0"
    result: Optional[Dict[str, Any]] = None
    error: Optional[Dict[str, Any]] = None
    id: str

def create_rpc_request(method: str, params: dict) -> JsonRpcRequest:
    return JsonRpcRequest(method=method, params=params, id=str(uuid.uuid4()))

def create_rpc_response(req_id: str, result: dict = None, error: dict = None) -> JsonRpcResponse:
    return JsonRpcResponse(id=req_id, result=result, error=error)
