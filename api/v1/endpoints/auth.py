import hashlib
import hmac
import uuid
from datetime import timedelta, datetime, timezone
from typing import Optional
from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import select, func, text
from sqlalchemy.ext.asyncio import AsyncSession
from core.security import (
    create_access_token,
    get_verified_caller,
    AuthenticatedIdentity,
    ACCESS_TOKEN_EXPIRE_MINUTES
)
from database.models import UserSettingRecord, OrderRecord, get_async_db
from core.config import settings
from core.secret_box import encrypt_secret
from core.telemetry import log_debug_telemetry, logger as _log

router = APIRouter()


def _guest_key(guest_id: str) -> str:
    from core.security import require_signing_secret
    return hmac.new(require_signing_secret(), f"guest:{guest_id}".encode(), hashlib.sha256).hexdigest()

class AuthResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user_id: str
    email: str
    role: str
    tier: str
    full_name: Optional[str] = "Agentic Shopper"
    guest_key: Optional[str] = None

class UserProfileResponse(BaseModel):
    user_id: str
    email: str
    role: str
    tier: str
    scopes: list[str]
    full_name: Optional[str] = "Agentic Shopper"

class GuestLoginRequest(BaseModel):
    guest_id: Optional[str] = Field(default=None, description="Previously issued guest identifier")
    guest_key: Optional[str] = Field(default=None, description="Proof issued with guest_id; without it the id is not reused")

@router.post("/guest", response_model=AuthResponse, summary="Bootstrap Guest Shopper Identity Token")
async def guest_login(req: Optional[GuestLoginRequest] = None):
    """
    Creates a signed JWT for anonymous guest shoppers so all queries have a verified identity.
    Reuses provided guest_id if stable to keep the same identity across page reloads.
    """
    # A guest id is reused only with the key the server issued for it. Accepting a bare id would let anyone
    # who learns it (they appear in order records) take over that shopper's cart, credit and orders.
    requested_id = req.guest_id.strip() if (req and req.guest_id) else None
    if requested_id and req and req.guest_key and hmac.compare_digest(_guest_key(requested_id), req.guest_key):
        guest_uuid = requested_id
    else:
        guest_uuid = f"usr_guest_{uuid.uuid4().hex[:20]}"

    email = f"{guest_uuid}@guest.agentic-commerce.internal"
    role = "shopper"
    tier = "standard"
    scopes = ["checkout", "browse", "commerce"]

    token_data = {
        "sub": guest_uuid,
        "email": email,
        "role": role,
        "tier": tier,
        "scopes": scopes,
        "user_metadata": {
            "role": role,
            "tier": tier
        }
    }

    token = create_access_token(token_data, expires_delta=timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES * 24))
    return AuthResponse(
        access_token=token,
        token_type="bearer",
        user_id=guest_uuid,
        email=email,
        role=role,
        tier=tier,
        guest_key=_guest_key(guest_uuid),
    )

@router.get("/me", response_model=UserProfileResponse, summary="Get Current Authenticated Identity")
async def get_me(caller: AuthenticatedIdentity = Depends(get_verified_caller)):
    """Validates the calling token and returns the caller profile claims."""
    meta = getattr(caller, "user_metadata", {}) or {}
    full_name = meta.get("full_name") if isinstance(meta, dict) else None
    return UserProfileResponse(
        user_id=caller.user_id or caller.sub,
        email=caller.email,
        role=caller.role,
        tier=caller.tier,
        scopes=caller.scopes,
        full_name=full_name or ("Agentic Shopper" if caller.role == "shopper" else "Enterprise Merchant")
    )


class ProfileResponse(BaseModel):
    user_id: str
    email: str
    role: str
    tier: str
    full_name: Optional[str] = None
    phone: Optional[str] = None
    shipping_address: Optional[str] = None
    loyalty_tier: str = "BRONZE"
    verified_loyalty_tier: str = "BRONZE"
    cumulative_spend_inr: float = 0.0
    next_tier: Optional[str] = "SILVER"
    spend_to_next_tier_inr: float = 10000.0
    openrouter_api_key_configured: bool = False
    single_limit_inr: float = 250000.0
    daily_cap_inr: float = 500000.0
    store_credit_balance_inr: float = 0.0


async def compute_user_loyalty(db: AsyncSession, user_id: str):
    from sqlalchemy import or_
    spend_stmt = select(func.coalesce(func.sum(OrderRecord.amount_inr), 0.0)).where(
        OrderRecord.user_id == user_id,
        or_(
            OrderRecord.status.in_(["SETTLED", "PAID", "PAID_PARTIAL"]),
            OrderRecord.delivery_status == "DELIVERED"
        )
    )
    res = await db.execute(spend_stmt)
    spend = float(res.scalar() or 0.0)

    if spend >= 50000.0:
        tier = "PLATINUM"
        next_tier = None
        needed = 0.0
    elif spend >= 25000.0:
        tier = "GOLD"
        next_tier = "PLATINUM"
        needed = 50000.0 - spend
    elif spend >= 10000.0:
        tier = "SILVER"
        next_tier = "GOLD"
        needed = 25000.0 - spend
    else:
        tier = "BRONZE"
        next_tier = "SILVER"
        needed = 10000.0 - spend

    return spend, tier, next_tier, needed


class ProfileUpdateRequest(BaseModel):
    full_name: Optional[str] = None
    phone: Optional[str] = None
    shipping_address: Optional[str] = None
    loyalty_tier: Optional[str] = None
    openrouter_api_key: Optional[str] = None
    single_limit_inr: Optional[float] = None
    daily_cap_inr: Optional[float] = None


@router.get("/profile", response_model=ProfileResponse, summary="Get Profile & User Settings")
async def get_user_profile(
    caller: AuthenticatedIdentity = Depends(get_verified_caller),
    db: AsyncSession = Depends(get_async_db)
):
    """Retrieve personal profile, shipping details, verified loyalty tier, and transaction limits from database."""
    user_id = caller.user_id or caller.sub
    spend, tier, next_tier, needed = await compute_user_loyalty(db, user_id)

    stmt = select(UserSettingRecord).where(UserSettingRecord.user_id == user_id)
    result = await db.execute(stmt)
    record = result.scalars().first()

    if not record:
        return ProfileResponse(
            user_id=user_id,
            email=caller.email,
            role=caller.role,
            tier=caller.tier,
            full_name="Agentic Shopper",
            phone=caller.phone,
            shipping_address="Bangalore, Karnataka, India",
            loyalty_tier=tier,
            verified_loyalty_tier=tier,
            cumulative_spend_inr=spend,
            next_tier=next_tier,
            spend_to_next_tier_inr=needed,
            openrouter_api_key_configured=False,
            single_limit_inr=250000.0,
            daily_cap_inr=500000.0,
            store_credit_balance_inr=0.0,
        )

    # Sync computed loyalty tier to record if different
    if record.loyalty_tier != tier:
        record.loyalty_tier = tier
        await db.commit()
        await db.refresh(record)

    return ProfileResponse(
        user_id=user_id,
        email=caller.email,
        role=caller.role,
        tier=caller.tier,
        full_name=record.full_name or "Agentic Shopper",
        phone=record.phone or caller.phone,
        shipping_address=record.shipping_address or "Bangalore, Karnataka, India",
        loyalty_tier=tier,
        verified_loyalty_tier=tier,
        cumulative_spend_inr=spend,
        next_tier=next_tier,
        spend_to_next_tier_inr=needed,
        openrouter_api_key_configured=bool(record.openrouter_api_key),
        single_limit_inr=float(record.single_limit_inr or 250000.0),
        daily_cap_inr=float(record.daily_cap_inr or 500000.0),
        store_credit_balance_inr=float(getattr(record, "store_credit_balance_inr", 0.0) or 0.0),
    )


@router.put("/profile", response_model=ProfileResponse, summary="Update Profile & User Settings")
async def update_user_profile(
    payload: ProfileUpdateRequest,
    caller: AuthenticatedIdentity = Depends(get_verified_caller),
    db: AsyncSession = Depends(get_async_db)
):
    """Update profile details, custom OpenRouter API key, and transaction gating limits."""
    user_id = caller.user_id or caller.sub
    spend, tier, next_tier, needed = await compute_user_loyalty(db, user_id)

    stmt = select(UserSettingRecord).where(UserSettingRecord.user_id == user_id)
    result = await db.execute(stmt)
    record = result.scalars().first()

    now = datetime.now(timezone.utc)
    if not record:
        record = UserSettingRecord(
            user_id=user_id,
            full_name=payload.full_name or "Agentic Shopper",
            phone=payload.phone or caller.phone,
            shipping_address=payload.shipping_address or "Bangalore, Karnataka, India",
            loyalty_tier=tier,
            openrouter_api_key=encrypt_secret(payload.openrouter_api_key.strip()) if payload.openrouter_api_key else None,
            single_limit_inr=payload.single_limit_inr or 250000.0,
            daily_cap_inr=payload.daily_cap_inr or 500000.0,
            store_credit_balance_inr=0.0,
            settings={},
            created_at=now,
            updated_at=now,
        )
        db.add(record)
    else:
        if payload.full_name is not None:
            record.full_name = payload.full_name
        if payload.phone is not None:
            record.phone = payload.phone
        if payload.shipping_address is not None:
            record.shipping_address = payload.shipping_address
        # Always enforce verified loyalty tier based on cumulative spend
        record.loyalty_tier = tier
        if payload.openrouter_api_key is not None:
            val = payload.openrouter_api_key.strip()
            if val:
                from api.v1.endpoints.config import verify_openrouter_api_key
                is_valid = await verify_openrouter_api_key(val)
                if not is_valid:
                    raise HTTPException(
                        status_code=status.HTTP_400_BAD_REQUEST,
                        detail="Invalid OpenRouter API Key: Upstream authentication check failed at https://openrouter.ai/api/v1/auth/key."
                    )
            record.openrouter_api_key = encrypt_secret(val) if val else None
            from api.v1.endpoints.resolution import _USER_KEY_CACHE
            _USER_KEY_CACHE.pop(user_id, None)
        if payload.single_limit_inr is not None:
            record.single_limit_inr = payload.single_limit_inr
        if payload.daily_cap_inr is not None:
            record.daily_cap_inr = payload.daily_cap_inr
        record.updated_at = now

    await db.commit()
    await db.refresh(record)

    # Persist per-user configuration to Redis
    try:
        from core.redis_client import get_async_redis_client
        import json
        aredis = await get_async_redis_client()
        if aredis:
            user_conf = {
                "single_limit_inr": record.single_limit_inr,
                "daily_cap_inr": record.daily_cap_inr,
            }
            await aredis.set(f"config:{user_id}", json.dumps(user_conf))
            if record.openrouter_api_key:
                await aredis.set(f"config:{user_id}:openrouter_api_key", record.openrouter_api_key)
            elif payload.openrouter_api_key == "":
                await aredis.delete(f"config:{user_id}:openrouter_api_key")
    except Exception as exc:
        _log.warning("per-user config cache write failed: %s", exc)

    return ProfileResponse(
        user_id=user_id,
        email=caller.email,
        role=caller.role,
        tier=caller.tier,
        full_name=record.full_name or "Agentic Shopper",
        phone=record.phone or caller.phone,
        shipping_address=record.shipping_address or "Bangalore, Karnataka, India",
        loyalty_tier=tier,
        verified_loyalty_tier=tier,
        cumulative_spend_inr=spend,
        next_tier=next_tier,
        spend_to_next_tier_inr=needed,
        openrouter_api_key_configured=bool(record.openrouter_api_key),
        single_limit_inr=float(record.single_limit_inr or 250000.0),
        daily_cap_inr=float(record.daily_cap_inr or 500000.0),
        store_credit_balance_inr=float(getattr(record, "store_credit_balance_inr", 0.0) or 0.0),
    )
