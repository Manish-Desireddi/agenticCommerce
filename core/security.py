import hmac
import os
import time
import jwt
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field
from fastapi import Depends, HTTPException, Security, status
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials, APIKeyHeader
from core.config import settings
from core.telemetry import logger

API_KEY_NAME = "X-API-Key"
api_key_header = APIKeyHeader(name=API_KEY_NAME, auto_error=False)

# Cryptographic token configuration (Supabase JWT / Internal HS256)
_PLACEHOLDER_JWT_SECRET = "super-secret-jwt-key-minimum-32-chars-long"


def _is_real_secret(value: Optional[str]) -> bool:
    return bool(value and value.strip() and value.strip() != _PLACEHOLDER_JWT_SECRET)


def _resolve_jwt_secret() -> str:
    # The placeholder is a known string; accepting it outside tests lets anyone mint valid tokens,
    # and Settings only validates it when ENVIRONMENT=production is set explicitly.
    for candidate in (
        os.environ.get("SUPABASE_JWT_SECRET"),
        os.environ.get("JWT_SECRET_KEY"),
        getattr(settings, "supabase_jwt_secret", None),
        getattr(settings, "jwt_secret_key", None),
    ):
        if _is_real_secret(candidate):
            return candidate.strip()
    if str(settings.environment).lower() == "test":
        return _PLACEHOLDER_JWT_SECRET
    raise RuntimeError("JWT_SECRET_KEY (or SUPABASE_JWT_SECRET) must be set to a non-placeholder value.")


JWT_SECRET_KEY = _resolve_jwt_secret()
JWT_ALGORITHM = getattr(settings, "jwt_algorithm", "HS256")
ACCESS_TOKEN_EXPIRE_MINUTES = getattr(settings, "access_token_expire_minutes", 60)

# HTTP Bearer scheme for standard Authorization: Bearer <jwt_token>
http_bearer_scheme = HTTPBearer(auto_error=False)


class AuthenticatedIdentity(BaseModel):
    """
    Cryptographically verified multi-tenant user identity.
    Binds user_id (sub), email, phone, role (shopper vs. merchant_admin), and tier.
    """
    user_id: str = Field(default="", description="Supabase UUID / User ID")
    sub: str = Field(description="Subject identifier / Customer ID")
    email: str = Field(description="Verified customer email address")
    phone: Optional[str] = Field(default=None, description="Verified customer phone number")
    tier: str = Field(default="standard", description="Customer loyalty/risk tier: standard, gold, vip, enterprise")
    role: str = Field(default="shopper", description="Access role: shopper, merchant_admin")
    scopes: List[str] = Field(default_factory=lambda: ["checkout", "browse", "commerce"])
    issued_at: Optional[float] = None
    expires_at: Optional[float] = None

    def model_post_init(self, __context: Any) -> None:
        if not self.user_id and self.sub:
            self.user_id = self.sub

    def to_context(self) -> Dict[str, Any]:
        """Convert verified claims to dictionary context for task injection."""
        return {
            "user_id": self.user_id or self.sub,
            "customer_id": self.sub,
            "email": self.email,
            "phone": self.phone,
            "customer_tier": self.tier,
            "role": self.role,
            "scopes": self.scopes,
            "authenticated": True,
        }


def create_access_token(
    data: Dict[str, Any],
    expires_delta: Optional[timedelta] = None
) -> str:
    """
    Cryptographically sign a JWT access token containing customer identity claims.
    """
    to_encode = data.copy()
    now = datetime.now(timezone.utc)
    expire = now + (expires_delta or timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES))
    to_encode.update({
        "exp": int(expire.timestamp()),
        "iat": int(now.timestamp()),
        "nbf": int(now.timestamp()),
    })
    return jwt.encode(to_encode, JWT_SECRET_KEY, algorithm=JWT_ALGORITHM)


def _get_verification_secrets() -> List[str]:
    candidates = [
        os.environ.get("SUPABASE_JWT_SECRET"),
        os.environ.get("JWT_SECRET_KEY"),
        getattr(settings, "supabase_jwt_secret", None),
        getattr(settings, "jwt_secret_key", None),
        JWT_SECRET_KEY,
    ]
    valid = []
    for s in candidates:
        if _is_real_secret(str(s) if s else None) and str(s).strip() not in valid:
            valid.append(str(s).strip())
    return valid


async def get_current_identity(
    credentials: Optional[HTTPAuthorizationCredentials] = Security(http_bearer_scheme)
) -> AuthenticatedIdentity:
    """
    Validates incoming JWT Bearer token with dual-secret fallback (Supabase JWT Secret + Internal JWT Secret),
    enforces algorithm bounds and expiration, skips audience enforcement (verify_aud=False),
    and extracts typed customer claims.
    Strict authentication is enforced across all environments; no development bypass allowed.
    """
    credentials_exception = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Could not validate credentials or invalid token format",
        headers={"WWW-Authenticate": "Bearer"},
    )

    if not credentials or not credentials.credentials:
        raise credentials_exception

    token = credentials.credentials.strip()
    # Reject dummy tokens immediately
    if len(token.split(".")) != 3:
        raise credentials_exception

    payload = None
    last_error = None
    expired = False

    for secret in _get_verification_secrets():
        try:
            payload = jwt.decode(
                token,
                secret,
                algorithms=[JWT_ALGORITHM],
                options={"verify_exp": True, "verify_iat": True, "verify_aud": False}
            )
            break
        except jwt.ExpiredSignatureError:
            expired = True
            break
        except jwt.InvalidTokenError as err:
            last_error = err
            continue

    if expired:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication token has expired",
            headers={"WWW-Authenticate": "Bearer"},
        )

    if not payload:
        raise credentials_exception

    sub: Optional[str] = payload.get("sub")
    if not sub:
        raise credentials_exception

    user_metadata = payload.get("user_metadata", {})
    app_metadata = payload.get("app_metadata", {})
    email: str = (
        payload.get("email")
        or user_metadata.get("email")
        or f"{sub}@agentic-commerce.internal"
    )

    extracted_role = app_metadata.get("role") or user_metadata.get("role") or payload.get("role") or "shopper"
    if extracted_role in ("admin", "merchant", "merchant_admin"):
        role_norm = "merchant_admin"
    else:
        role_norm = "shopper"

    return AuthenticatedIdentity(
        user_id=sub,
        sub=sub,
        email=email,
        phone=payload.get("phone", user_metadata.get("phone")),
        tier=payload.get("tier", "standard"),
        role=role_norm,
        scopes=payload.get("scopes", ["checkout", "browse", "commerce"]),
        issued_at=payload.get("iat"),
        expires_at=payload.get("exp"),
    )


def verify_token_string(token: str) -> AuthenticatedIdentity:
    """
    Verifies a raw JWT string (e.g. from an SSE query parameter ?token=...)
    and returns a validated AuthenticatedIdentity.
    """
    if not token or len(token.strip().split(".")) != 3:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required for telemetry stream",
            headers={"WWW-Authenticate": "Bearer"},
        )

    token = token.strip()
    payload = None
    expired = False

    for secret in _get_verification_secrets():
        try:
            payload = jwt.decode(
                token,
                secret,
                algorithms=[JWT_ALGORITHM],
                options={"verify_exp": True, "verify_iat": True, "verify_aud": False}
            )
            break
        except jwt.ExpiredSignatureError:
            expired = True
            break
        except jwt.InvalidTokenError:
            continue

    if expired:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication token has expired",
            headers={"WWW-Authenticate": "Bearer"},
        )

    if not payload:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required for telemetry stream",
            headers={"WWW-Authenticate": "Bearer"},
        )

    sub: Optional[str] = payload.get("sub")
    if not sub:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token missing subject identifier",
            headers={"WWW-Authenticate": "Bearer"},
        )

    user_metadata = payload.get("user_metadata", {})
    app_metadata = payload.get("app_metadata", {})
    email: str = (
        payload.get("email")
        or user_metadata.get("email")
        or f"{sub}@agentic-commerce.internal"
    )

    extracted_role = app_metadata.get("role") or user_metadata.get("role") or payload.get("role") or "shopper"
    role_norm = "merchant_admin" if extracted_role in ("admin", "merchant", "merchant_admin") else "shopper"

    return AuthenticatedIdentity(
        user_id=sub,
        sub=sub,
        email=email,
        phone=payload.get("phone", user_metadata.get("phone")),
        tier=payload.get("tier", "standard"),
        role=role_norm,
        scopes=payload.get("scopes", ["checkout", "browse", "commerce"]),
        issued_at=payload.get("iat"),
        expires_at=payload.get("exp"),
    )


def _key_matches(presented: str, configured: str) -> bool:
    return bool(configured) and hmac.compare_digest(presented.encode("utf-8"), configured.strip().encode("utf-8"))


def identity_for_api_key(api_key: Optional[str]) -> Optional[AuthenticatedIdentity]:
    """Maps an X-API-Key to an identity. There are no built-in keys.

      * MERCHANT_API_KEY  -> merchant_admin. Server-side secret; never ship it to a browser.
      * API_KEY           -> storefront shopper only. This is the key the frontend may embed
                             (NEXT_PUBLIC_API_KEY), so it can never carry admin authority.
      * ENVIRONMENT=test  -> any non-empty key is accepted as admin so the test-suite needs no secrets.
    Anything else (including every key in production when none is configured) is rejected."""
    key = (api_key or "").strip()
    if not key:
        return None
    if _key_matches(key, os.environ.get("MERCHANT_API_KEY", "")) or (
        os.environ.get("ENVIRONMENT", "").lower() == "test"
    ):
        role = "merchant_admin"
    elif _key_matches(key, os.environ.get("API_KEY", "")):
        role = "shopper"
    else:
        return None
    is_admin = role == "merchant_admin"
    return AuthenticatedIdentity(
        sub="merchant_admin_user" if is_admin else "storefront_user",
        email="admin@agentic-commerce.internal" if is_admin else "storefront@agentic-commerce.internal",
        phone=None,
        tier="enterprise" if is_admin else "standard",
        role=role,
        scopes=["checkout", "browse", "commerce", "admin"] if is_admin else ["checkout", "browse", "commerce"],
        issued_at=time.time(),
        expires_at=time.time() + 3600,
    )


def _bind_model_caller(identity: AuthenticatedIdentity) -> AuthenticatedIdentity:
    """Live model calls in this request count against this shopper's daily share of the free quota. Only token
    identities are bound: an API-key identity is shared by every client holding the key."""
    from core.model_budget import caller_user_id
    caller_user_id.set(identity.user_id or identity.sub)
    return identity


async def get_verified_caller(
    credentials: Optional[HTTPAuthorizationCredentials] = Security(http_bearer_scheme),
    api_key: Optional[str] = Security(api_key_header),
) -> AuthenticatedIdentity:
    """
    Unified dual-mode authentication dependency.
    Validates either Authorization: Bearer <jwt> or X-API-Key header.
    When a valid X-API-Key is presented, synthesizes an AuthenticatedIdentity for the caller.
    """
    if credentials and credentials.credentials:
        return _bind_model_caller(await get_current_identity(credentials=credentials))

    if api_key and api_key.strip():
        identity = identity_for_api_key(api_key)
        if identity is None:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid X-API-Key",
                headers={"WWW-Authenticate": "Bearer"},
            )
        return identity

    raise HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Could not validate credentials: Missing or invalid Bearer token / X-API-Key",
        headers={"WWW-Authenticate": "Bearer"},
    )


async def get_verified_caller_or_shopper(
    credentials: Optional[HTTPAuthorizationCredentials] = Security(http_bearer_scheme),
    api_key: Optional[str] = Security(api_key_header),
) -> AuthenticatedIdentity:
    """
    Permissive dual-mode authentication dependency for storefront & developer controls.
    Validates identity if present, or mints a valid guest shopper identity if unauthenticated.
    Prevents 401 Unauthorized crashes on model switching and config inspection.
    """
    try:
        if credentials and credentials.credentials:
            return _bind_model_caller(await get_current_identity(credentials=credentials))
    except HTTPException:
        pass

    identity = identity_for_api_key(api_key)
    if identity is not None:
        return identity

    return AuthenticatedIdentity(
        sub="guest_shopper",
        email="guest@agentic-commerce.internal",
        phone=None,
        tier="standard",
        role="shopper",
        scopes=["checkout", "browse", "commerce"],
        issued_at=time.time(),
        expires_at=time.time() + 3600,
    )


async def get_optional_identity(
    credentials: Optional[HTTPAuthorizationCredentials] = Security(http_bearer_scheme),
    api_key: Optional[str] = Security(api_key_header),
) -> Optional[AuthenticatedIdentity]:
    """
    Optional authentication dependency for public endpoints (such as catalog browsing).
    Returns AuthenticatedIdentity if valid credentials are provided, or None if anonymous.
    Never raises HTTP 401 for absent credentials.
    """
    try:
        if credentials and credentials.credentials:
            return await get_current_identity(credentials=credentials)
    except HTTPException:
        pass

    return identity_for_api_key(api_key)


async def validate_api_key(
    caller: AuthenticatedIdentity = Depends(get_verified_caller),
) -> str:
    """
    Backwards-compatible bridge returning verified identity ID or API key subject.
    Delegates to get_verified_caller for dual-mode JWT / X-API-Key verification.
    """
    return caller.sub


async def require_merchant_admin(
    caller: AuthenticatedIdentity = Depends(get_verified_caller)
) -> AuthenticatedIdentity:
    """Strictly gate administrative routes to verified merchant_admin identities."""
    if caller.role != "merchant_admin":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Forbidden: Action requires 'merchant_admin' role authority."
        )
    return caller



def require_signing_secret() -> bytes:
    """HMAC signing key. There is deliberately no hardcoded fallback: an unset secret fails closed."""
    secret = str(getattr(settings, "jwt_secret_key", "") or "").strip()
    if not secret:
        raise HTTPException(status_code=503, detail="Signing secret is not configured; refusing to issue or verify signatures.")
    return secret.encode("utf-8")
