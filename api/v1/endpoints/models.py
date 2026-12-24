import logging
import time
from typing import Any, Dict, List
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from core.llm_provider import llm_provider, LLMProviderConfig
from core.security import AuthenticatedIdentity, get_verified_caller, get_verified_caller_or_shopper, require_merchant_admin

logger = logging.getLogger(__name__)

router = APIRouter()

_model_health_cache: Dict[str, Any] = {}
_model_health_cache_time: float = 0.0

_openrouter_free_cache: Dict[str, Any] = {}
_openrouter_free_cache_time: float = 0.0

_models_catalog_cache: Dict[str, Any] = {}
_models_catalog_cache_time: float = 0.0


class ModelSwitchRequest(BaseModel):
    model_id: str


class ModelSwitchResponse(BaseModel):
    status: str
    active_model: LLMProviderConfig


@router.get('/')
async def list_models() -> Dict[str, Any]:
    """List all registered LLM models with their capabilities (cached for 300s)."""
    global _models_catalog_cache, _models_catalog_cache_time
    now = time.time()
    if _models_catalog_cache and (now - _models_catalog_cache_time < 300.0):
        cached = dict(_models_catalog_cache)
        cached['active_model_id'] = llm_provider.active_model_id
        active = llm_provider.get_active_model()
        cached['active_model'] = active.model_dump()
        return cached

    models = llm_provider.refresh_model_catalog()
    active = llm_provider.get_active_model()
    result = {
        'models': [m.model_dump() for m in models],
        'active_model_id': llm_provider.active_model_id,
        'active_model': active.model_dump(),
        'circuit_breakers': llm_provider.get_circuit_breaker_status(),
        'count': len(models)
    }
    _models_catalog_cache = result
    _models_catalog_cache_time = now
    return result


@router.patch('/active')
async def switch_active_model(
    request: ModelSwitchRequest,
    caller: AuthenticatedIdentity = Depends(require_merchant_admin)
) -> ModelSwitchResponse:
    """Switch the shared active LLM. Merchant admins only: the model is global, so a guest switching it would
    change every other visitor's agents."""
    try:
        global _models_catalog_cache_time
        new_model = llm_provider.set_active_model(request.model_id)
        _models_catalog_cache_time = 0.0
        return ModelSwitchResponse(status='success', active_model=new_model)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.get('/health')
async def check_model_health(
    caller: AuthenticatedIdentity = Depends(get_verified_caller_or_shopper)
) -> Dict[str, Any]:
    """Check OpenRouter cloud connectivity and model availability (cached for 300s)."""
    global _model_health_cache, _model_health_cache_time
    now = time.time()
    if _model_health_cache and (now - _model_health_cache_time < 300.0):
        return dict(_model_health_cache)

    import httpx
    from core.config import settings
    
    openrouter_status = 'unreachable'
    available_models: List[str] = []
    
    headers = {"User-Agent": "AgenticCommerce/1.0"}
    if settings.openrouter_api_key:
        headers["Authorization"] = f"Bearer {settings.openrouter_api_key}"
    
    try:
        async with httpx.AsyncClient(timeout=5.0) as client:
            resp = await client.get(f'{settings.openrouter_base_url}/models', headers=headers)
            if resp.status_code == 200:
                openrouter_status = 'connected'
                data = resp.json()
                available_models = [m['id'] for m in data.get('data', [])[:10]]
            else:
                openrouter_status = f'http_{resp.status_code}'
    except Exception as e:
        logger.warning('OpenRouter health check failed: %s', e)
        openrouter_status = f'error: {str(e)[:100]}'
    
    result = {
        'openrouter_status': openrouter_status,
        'openrouter_base_url': settings.openrouter_base_url,
        'sample_available_models': available_models,
        'active_model_id': llm_provider.active_model_id,
        'registered_models': [m.provider_id for m in llm_provider.list_available_models()]
    }
    _model_health_cache = result
    _model_health_cache_time = now
    return result


@router.get('/budget', summary="Today's model reply cache hits and the per-visitor live-call limits")
async def model_budget_stats() -> Dict[str, Any]:
    """Each cache hit is one request not spent on the shared free OpenRouter quota. Aggregate counts only."""
    from core.config import settings
    from core.model_budget import daily_stats
    stats = await daily_stats()
    lookups = stats["hits"] + stats["misses"]
    return {
        "day_utc": time.strftime("%Y-%m-%d", time.gmtime()),
        "cache_hits": stats["hits"],
        "cache_misses": stats["misses"],
        "hit_rate": round(stats["hits"] / lookups, 3) if lookups else None,
        "cache_ttl_s": settings.model_cache_ttl_s,
        "live_calls_per_user_day": settings.model_requests_per_user_day,
        "live_calls_per_ip_day": settings.model_requests_per_ip_day,
    }


@router.get('/free', summary="Free OpenRouter models a visitor can pick for their own requests")
async def list_free_models(
    caller: AuthenticatedIdentity = Depends(get_verified_caller_or_shopper)
) -> Dict[str, Any]:
    """Live free-tier catalog plus per-model cooldowns. Selection is per request (X-Model-Id), never global."""
    from core.free_models import catalog_snapshot, daily_limit_remaining_s, default_model_id, get_free_models
    await get_free_models()
    # The account-wide daily cap parks every model at once; say so instead of showing each as "busy".
    return {
        'default_id': default_model_id(),
        'models': catalog_snapshot(),
        'daily_allowance_used_up': daily_limit_remaining_s() > 0,
        'limits': 'Free models share a small request quota; a busy model recovers within a minute.',
    }


@router.get('/openrouter-free', summary="Fetch Live 100% Free Tool-Capable Models from OpenRouter")
async def list_openrouter_free_tool_models(
    caller: AuthenticatedIdentity = Depends(get_verified_caller_or_shopper)
) -> Dict[str, Any]:
    """Fetch live catalog from OpenRouter filtered strictly for 100% free tool-capable models (cached for 300s)."""
    global _openrouter_free_cache, _openrouter_free_cache_time
    now = time.time()
    if _openrouter_free_cache and (now - _openrouter_free_cache_time < 300.0):
        return dict(_openrouter_free_cache)

    import httpx
    from core.config import settings

    headers = {"User-Agent": "AgenticCommerce/1.0"}
    if settings.openrouter_api_key:
        headers["Authorization"] = f"Bearer {settings.openrouter_api_key}"

    free_tool_models = []
    try:
        async with httpx.AsyncClient(timeout=8.0) as client:
            resp = await client.get(f"{settings.openrouter_base_url}/models?supported_parameters=tools&sort=pricing-low-to-high", headers=headers)
            if resp.status_code == 200:
                raw_data = resp.json().get("data", [])
                for m in raw_data:
                    mid = m.get("id", "")
                    pricing = m.get("pricing", {})
                    prompt_price = float(pricing.get("prompt") or 0.0)
                    compl_price = float(pricing.get("completion") or 0.0)
                    is_free = (prompt_price == 0.0 and compl_price == 0.0) or mid.endswith(":free")

                    supported_params = m.get("supported_parameters", []) or []
                    has_tools = "tools" in supported_params or "tool_choice" in supported_params

                    if is_free and has_tools:
                        free_tool_models.append({
                            "id": mid,
                            "name": m.get("name", mid),
                            "context_length": m.get("context_length", 4096),
                            "pricing": pricing,
                            "supported_parameters": supported_params
                        })
    except Exception as e:
        logger.warning("Failed to fetch live OpenRouter models: %s", e)

    if not free_tool_models:
        free_tool_models = [
            {"id": "openrouter/free", "name": "OpenRouter Free Auto-Router", "context_length": 131072, "pricing": {"prompt": 0, "completion": 0}, "supported_parameters": ["tools", "tool_choice"]},
            {"id": "meta-llama/llama-3.3-70b-instruct:free", "name": "Llama 3.3 70B Instruct (Free)", "context_length": 131072, "pricing": {"prompt": 0, "completion": 0}, "supported_parameters": ["tools", "tool_choice"]},
            {"id": "mistralai/mistral-small-3.2-24b-instruct:free", "name": "Mistral Small 24B Instruct (Free)", "context_length": 32768, "pricing": {"prompt": 0, "completion": 0}, "supported_parameters": ["tools", "tool_choice"]},
            {"id": "google/gemini-2.0-flash-exp:free", "name": "Gemini 2.0 Flash Exp (Free)", "context_length": 1048576, "pricing": {"prompt": 0, "completion": 0}, "supported_parameters": ["tools", "tool_choice"]},
            {"id": "qwen/qwen-2.5-72b-instruct:free", "name": "Qwen 2.5 72B Instruct (Free)", "context_length": 32768, "pricing": {"prompt": 0, "completion": 0}, "supported_parameters": ["tools", "tool_choice"]},
        ]

    result = {
        "count": len(free_tool_models),
        "models": free_tool_models
    }
    _openrouter_free_cache = result
    _openrouter_free_cache_time = now
    return result
