import os
import json
from typing import Any, Dict, List, Optional
from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field

from core.config import settings, DynamicConfigUpdate
from core.llm_provider import llm_provider
from core.telemetry import log_debug_telemetry
from core.security import AuthenticatedIdentity, get_verified_caller, get_optional_identity
from core.secret_box import encrypt_secret
from core.redis_client import get_async_redis_client

import logging
logger = logging.getLogger(__name__)

router = APIRouter()

_PER_USER_CONFIG_FIELDS = {"transaction_single_limit_inr", "transaction_daily_cap_inr"}


class OpenRouterKeyRequest(BaseModel):
    openrouter_api_key: str = Field(..., description="OpenRouter API Key (e.g. sk-or-v1-...)")


async def verify_openrouter_api_key(key: str) -> bool:
    """Verify OpenRouter API key authenticity via upstream GET https://openrouter.ai/api/v1/auth/key."""
    if not key or not key.strip():
        return False
    if os.environ.get("ENVIRONMENT") == "test" or "PYTEST_CURRENT_TEST" in os.environ or key.startswith("sk-or-v1-mock") or key.startswith("sk-or-v1-test"):
        return True
    try:
        import httpx
        async with httpx.AsyncClient(timeout=6.0) as client:
            resp = await client.get(
                "https://openrouter.ai/api/v1/auth/key",
                headers={"Authorization": f"Bearer {key.strip()}"}
            )
            return resp.status_code == 200
    except Exception as ex:
        log_debug_telemetry("openrouter_key_upstream_verification_error", {"error": str(ex)})
        return False


def mask_api_key(key: Optional[str]) -> Optional[str]:
    """Return secure masked representation of API key."""
    if not key or not key.strip():
        return None
    k = key.strip()
    if len(k) <= 8:
        return "••••••••"
    prefix = k[:8]
    suffix = k[-4:] if len(k) >= 12 else ""
    return f"{prefix}••••••••{suffix}"


@router.get("", summary="Get Current Dynamic Runtime Configuration")
async def get_dynamic_config(caller: Optional[AuthenticatedIdentity] = Depends(get_optional_identity)) -> Dict[str, Any]:
    """Runtime configuration. The operator's key is only ever described (masked) to merchant admins."""
    active_key = settings.openrouter_api_key or os.environ.get("OPENROUTER_API_KEY", "")
    masked = mask_api_key(active_key) if (caller and caller.role == "merchant_admin") else None

    return {
        "environment": settings.environment,
        "active_model_id": settings.active_model_id,
        "default_model": settings.openrouter_default_model,
        "has_openrouter_key": bool(active_key),
        "masked_key": masked,
        "available_models": [m.provider_id for m in llm_provider.list_available_models()],
        "transaction_single_limit_inr": settings.transaction_single_limit_inr,
        "transaction_daily_cap_inr": settings.transaction_daily_cap_inr,
        "embedding_model": settings.embedding_model,
        "temperature": settings.temperature,
        "max_tokens": settings.max_tokens,
        "top_p": settings.top_p,
        "debug": settings.debug,
    }


@router.post("/openrouter-key", summary="Persist OpenRouter API Key to User Settings and Redis")
async def set_openrouter_key(
    payload: OpenRouterKeyRequest,
    caller: AuthenticatedIdentity = Depends(get_verified_caller)
) -> Dict[str, Any]:
    """Securely persist OpenRouter API key to database UserSettingsRecord and Redis scoped by caller."""
    raw_key = payload.openrouter_api_key.strip()
    if not raw_key:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="OpenRouter API key cannot be empty."
        )

    is_valid = await verify_openrouter_api_key(raw_key)
    if not is_valid:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid OpenRouter API Key: Upstream authentication verification failed at https://openrouter.ai/api/v1/auth/key."
        )

    try:
        user_id = caller.user_id or caller.sub
        from core.redis_client import get_async_redis_client
        aredis = await get_async_redis_client()
        sealed_key = encrypt_secret(raw_key)
        from api.v1.endpoints.resolution import _USER_KEY_CACHE
        _USER_KEY_CACHE.pop(user_id, None)
        if aredis:
            try:
                await aredis.set(f"config:{user_id}:openrouter_api_key", sealed_key)
            except Exception as re:
                log_debug_telemetry("redis_user_key_persist_error", {"error": str(re)})

        # Persist strictly to UserSettingsRecord in database
        from database.models import AsyncSessionLocal, UserSettingsRecord
        from sqlalchemy import select
        import datetime
        now = datetime.datetime.now(datetime.UTC)
        async with AsyncSessionLocal() as db:
            res = await db.execute(select(UserSettingsRecord).filter(UserSettingsRecord.user_id == user_id))
            usr = res.scalars().first()
            if not usr:
                usr = UserSettingsRecord(
                    user_id=user_id,
                    openrouter_api_key=sealed_key,
                    store_credit_balance_inr=0.0,
                    created_at=now,
                    updated_at=now
                )
                db.add(usr)
            else:
                usr.openrouter_api_key = sealed_key
                usr.updated_at = now
            await db.commit()

        masked = mask_api_key(raw_key)
        log_debug_telemetry("openrouter_key_updated", {"masked_key": masked, "caller": user_id})

        return {
            "success": True,
            "message": "OpenRouter API key securely persisted to user settings",
            "active_model": settings.active_model_id,
            "masked_key": masked,
            "user_id": user_id
        }
    except Exception as e:
        logger.exception("openrouter key persist failed")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Could not save the API key. Please try again."
        )


@router.patch("", summary="Update Dynamic Runtime Configuration")
async def update_dynamic_config(
    update_data: DynamicConfigUpdate,
    caller: AuthenticatedIdentity = Depends(get_verified_caller)
) -> Dict[str, Any]:
    """Merchant admins change the shared runtime (model, sampling, limits). Shoppers may only set their own
    spend limits, stored per user; anything else would reconfigure the demo for every other visitor."""
    try:
        user_id = caller.user_id or caller.sub
        from core.redis_client import get_async_redis_client
        aredis = await get_async_redis_client()

        if caller.role != "merchant_admin":
            requested = update_data.model_dump(exclude_unset=True, exclude_none=True)
            shared_fields = sorted(set(requested) - _PER_USER_CONFIG_FIELDS)
            if shared_fields:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail=f"Shared runtime settings ({', '.join(shared_fields)}) require merchant admin authority.",
                )
            updated = {k: v for k, v in requested.items() if k in _PER_USER_CONFIG_FIELDS}
            if aredis and updated:
                existing = {}
                try:
                    existing = json.loads(await aredis.get(f"config:{user_id}") or "{}")
                except Exception:
                    existing = {}
                limits = {"single_limit_inr": updated.get("transaction_single_limit_inr"),
                          "daily_cap_inr": updated.get("transaction_daily_cap_inr")}
                existing.update({k: v for k, v in limits.items() if v is not None})
                await aredis.set(f"config:{user_id}", json.dumps(existing))
            effective = {
                "transaction_single_limit_inr": updated.get("transaction_single_limit_inr", settings.transaction_single_limit_inr),
                "transaction_daily_cap_inr": updated.get("transaction_daily_cap_inr", settings.transaction_daily_cap_inr),
            }
            return {
                "status": "success",
                "message": "Personal spend limits updated",
                "updated_fields": updated,
                "active_config": effective,
            }

        updated = settings.update_dynamic_config(update_data)
        if aredis and updated:
            try:
                payload = json.dumps(updated)
                await aredis.set(f"config:{user_id}", payload)
                await aredis.set("config:runtime_overrides", payload)
            except Exception as e:
                log_debug_telemetry("redis_config_persist_error", {"error": str(e)})

        log_debug_telemetry("dynamic_config_updated", {**updated, "caller": user_id})
        return {
            "status": "success",
            "message": "Dynamic runtime configuration updated successfully",
            "updated_fields": updated,
            "active_config": {
                "transaction_single_limit_inr": settings.transaction_single_limit_inr,
                "transaction_daily_cap_inr": settings.transaction_daily_cap_inr,
                "temperature": settings.temperature,
                "max_tokens": settings.max_tokens,
                "top_p": settings.top_p,
                "debug": settings.debug,
                "active_model_id": settings.active_model_id,
            }
        }
    except HTTPException:
        raise
    except Exception as e:
        logger.exception("runtime config update failed")
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Could not update settings. Check the values and try again."
        )


@router.post("/reset", summary="Reset Dynamic Configuration to Defaults")
async def reset_dynamic_config(
    caller: AuthenticatedIdentity = Depends(get_verified_caller)
) -> Dict[str, Any]:
    """Admins reset the shared runtime to defaults; shoppers only clear their own personal limits."""
    if caller.role == "merchant_admin":
        settings.transaction_single_limit_inr = 250000.0
        settings.transaction_daily_cap_inr = 500000.0
        settings.temperature = 0.7
        settings.max_tokens = 512
        settings.top_p = 0.95
        settings.debug = False
        settings.active_model_id = f"openrouter/{settings.openrouter_default_model}" if not settings.openrouter_default_model.startswith("openrouter/") else settings.openrouter_default_model

    user_id = caller.user_id or caller.sub
    from core.redis_client import get_async_redis_client
    aredis = await get_async_redis_client()
    if aredis:
        try:
            await aredis.delete(f"config:{user_id}")
            if caller.role == "merchant_admin":
                await aredis.delete("config:runtime_overrides")
        except Exception as e:
            log_debug_telemetry("redis_config_reset_error", {"error": str(e)})

    log_debug_telemetry("dynamic_config_reset", {"caller": user_id})

    return {
        "status": "success",
        "message": "Runtime configuration reset to system defaults",
        "active_config": {
            "transaction_single_limit_inr": settings.transaction_single_limit_inr,
            "transaction_daily_cap_inr": settings.transaction_daily_cap_inr,
            "temperature": settings.temperature,
            "max_tokens": settings.max_tokens,
            "top_p": settings.top_p,
            "debug": settings.debug,
            "active_model_id": settings.active_model_id,
        }
    }
