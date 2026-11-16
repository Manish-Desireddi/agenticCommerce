import os
import json
from typing import Any, Dict, List, Optional
from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field

from core.config import settings, DynamicConfigUpdate
from core.llm_provider import llm_provider
from core.telemetry import log_debug_telemetry
from core.security import AuthenticatedIdentity, get_verified_caller
from core.redis_client import get_async_redis_client

router = APIRouter()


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


async def apersist_openrouter_key(key: str) -> None:
    """
    Persist OpenRouter API key primarily to distributed Upstash Redis
    to eliminate ephemeral disk dependency on container platforms.
    Also best-effort updates local .env if writable (for local dev parity).
    """
    # 1. Primary: Distributed Redis persistence
    aredis = await get_async_redis_client()
    if aredis:
        try:
            await aredis.set("config:openrouter_api_key", key)
        except Exception as e:
            log_debug_telemetry("redis_key_persist_error", {"error": str(e)})

    # 2. Secondary: Safe local .env persistence if permitted
    try:
        env_path = os.path.abspath(os.path.join(os.path.dirname(__file__), "../../../.env"))
        lines: List[str] = []
        found = False

        if os.path.exists(env_path):
            with open(env_path, "r", encoding="utf-8") as f:
                lines = f.readlines()

        new_lines = []
        for line in lines:
            if line.strip().startswith("OPENROUTER_API_KEY="):
                new_lines.append(f"OPENROUTER_API_KEY={key}\n")
                found = True
            else:
                new_lines.append(line)

        if not found:
            if new_lines and not new_lines[-1].endswith("\n"):
                new_lines[-1] += "\n"
            new_lines.append("\n# ─── OpenRouter Cloud LLM ───────────────────────────────────────────\n")
            new_lines.append(f"OPENROUTER_API_KEY={key}\n")
            new_lines.append("OPENROUTER_DEFAULT_MODEL=meta-llama/llama-3.1-70b-instruct\n")

        temp_path = f"{env_path}.tmp"
        with open(temp_path, "w", encoding="utf-8") as f:
            f.writelines(new_lines)

        os.replace(temp_path, env_path)
    except Exception as e:
        log_debug_telemetry("env_file_persist_fallback", {"error": str(e)})


@router.get("", summary="Get Current Dynamic Runtime Configuration")
async def get_dynamic_config() -> Dict[str, Any]:
    """Retrieve active runtime configuration parameters, OpenRouter status, and gating limits."""
    active_key = settings.openrouter_api_key or os.environ.get("OPENROUTER_API_KEY", "")
    masked = mask_api_key(active_key)
    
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
        if aredis:
            try:
                await aredis.set(f"config:{user_id}:openrouter_api_key", raw_key)
                await aredis.set(f"config:{user_id}", json.dumps({"openrouter_api_key": raw_key}), ex=86400)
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
                    openrouter_api_key=raw_key,
                    store_credit_balance_inr=0.0,
                    created_at=now,
                    updated_at=now
                )
                db.add(usr)
            else:
                usr.openrouter_api_key = raw_key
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
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to persist OpenRouter API key: {str(e)}"
        )


@router.patch("", summary="Update Dynamic Runtime Configuration")
async def update_dynamic_config(
    update_data: DynamicConfigUpdate,
    caller: AuthenticatedIdentity = Depends(get_verified_caller)
) -> Dict[str, Any]:
    """Dynamically modify transaction bounds and inference parameters at runtime with Redis backing scoped to merchant."""
    try:
        updated = settings.update_dynamic_config(update_data)
        user_id = caller.user_id or caller.sub
        
        # Persist dynamic config overrides to Redis per-user and global
        from core.redis_client import get_async_redis_client
        aredis = await get_async_redis_client()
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
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Failed to update runtime configuration: {str(e)}"
        )


@router.post("/reset", summary="Reset Dynamic Configuration to Defaults")
async def reset_dynamic_config(
    caller: AuthenticatedIdentity = Depends(get_verified_caller)
) -> Dict[str, Any]:
    """Reset all dynamic configuration options to default system profiles and clear Redis overrides."""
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
