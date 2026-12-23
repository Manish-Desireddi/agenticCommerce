import os
import re
from typing import Optional, List
from pydantic_settings import BaseSettings
from pydantic import BaseModel, Field, field_validator, model_validator, AliasChoices


def normalize_openrouter_model_id(model_id: Optional[str]) -> str:
    """
    Normalizes OpenRouter model IDs:
    - Preserves meta-models 'openrouter/free', 'openrouter/auto'
    - Strips leading 'openrouter/' prefix from vendor-qualified models (e.g. 'openrouter/nvidia/nemotron...' -> 'nvidia/nemotron...')
    """
    if not model_id:
        return "openrouter/free"
    clean = model_id.strip()
    if clean in ("openrouter/free", "openrouter/auto"):
        return clean
    if clean.startswith("openrouter/"):
        parts = clean.split("/")
        if len(parts) >= 3:
            return clean[len("openrouter/"):]
    return clean


ROUTER_MODEL_ID = "openrouter/free"
_FREE_MODEL_ID_RE = re.compile(r"^~?[a-z0-9][a-z0-9._-]*/[a-z0-9][a-z0-9._:/-]*$", re.IGNORECASE)


def is_free_model_id(model_id: Optional[str]) -> bool:
    """True only for ids OpenRouter guarantees are free: the `openrouter/free` router or a `:free` variant."""
    if not model_id:
        return False
    mid = normalize_openrouter_model_id(model_id)
    if len(mid) > 120:
        return False
    if mid == ROUTER_MODEL_ID:
        return True
    return bool(_FREE_MODEL_ID_RE.fullmatch(mid)) and mid.endswith(":free")


class DynamicConfigUpdate(BaseModel):
    transaction_single_limit_inr: Optional[float] = None
    transaction_daily_cap_inr: Optional[float] = None
    temperature: Optional[float] = None
    max_tokens: Optional[int] = None
    top_p: Optional[float] = None
    debug: Optional[bool] = None
    active_model_id: Optional[str] = None

    @model_validator(mode="after")
    def normalize_model(self):
        if self.active_model_id is not None:
            self.active_model_id = normalize_openrouter_model_id(self.active_model_id)
        return self


class Settings(BaseSettings):
    app_name: str = "Agentic Commerce Engine"
    app_version: str = "1.0.0"
    environment: str = Field(default="development", validation_alias="ENVIRONMENT")
    # Compressed demo clock: a paid order walks PROCESSING -> SHIPPED -> OUT_FOR_DELIVERY -> DELIVERED over this span.
    demo_delivery_minutes: float = Field(default=3.0, validation_alias="DEMO_DELIVERY_MINUTES")
    debug: bool = Field(default=False, validation_alias="DEBUG")
    
    # API Configurations
    api_prefix: str = "/api/v1"
    backend_host: str = Field(default="0.0.0.0", validation_alias="HOST")
    backend_port: int = Field(default=8000, validation_alias="PORT")
    frontend_url: str = Field(default="http://localhost:3000", validation_alias="FRONTEND_URL")
    
    # OpenRouter Cloud LLM Configurations
    openrouter_api_key: str = Field(default="", validation_alias="OPENROUTER_API_KEY")
    openrouter_base_url: str = Field(
        default="https://openrouter.ai/api/v1",
        validation_alias="OPENROUTER_BASE_URL",
    )
    openrouter_default_model: str = "openrouter/free"
    
    # Cloud Embedding & Model Inference
    embedding_batch_size: int = 32
    embedding_model: str = "openrouter/openai/text-embedding-3-small"
    embedding_dimensions: int = 384
    llm_model_id: str = "openrouter/free"
    enable_mcts_exploration: bool = False
    temperature: float = 0.7
    max_tokens: int = 1600
    top_p: float = 0.95
    
    # Multi-LLM Provider Configuration
    active_model_id: str = Field(
        default="openrouter/nvidia/nemotron-3.5-lightning:free",
        validation_alias="ACTIVE_MODEL_ID",
    )
    llm_fallback_chain: list = Field(
        default=[],
    )
    max_react_iterations: int = Field(default=5, validation_alias="MAX_REACT_ITERATIONS")

    @field_validator("openrouter_default_model", "active_model_id", "llm_model_id", mode="after")
    @classmethod
    def _free_models_only(cls, value: str) -> str:
        # The deployment runs on the OpenRouter free tier; a paid id left in the environment degrades to the router.
        return value if is_free_model_id(value) else ROUTER_MODEL_ID
    
    # Supabase Authentication & Multi-Tenant RLS
    supabase_url: str = Field(default="", validation_alias="SUPABASE_URL")
    supabase_anon_key: str = Field(default="", validation_alias="SUPABASE_ANON_KEY")
    supabase_jwt_secret: str = Field(
        default="super-secret-jwt-key-minimum-32-chars-long",
        validation_alias="SUPABASE_JWT_SECRET"
    )
    jwt_secret_key: str = Field(
        default="super-secret-jwt-key-minimum-32-chars-long",
        validation_alias="JWT_SECRET_KEY"
    )
    database_url: str = Field(default="", validation_alias="DATABASE_URL")

    # Pinecone Serverless Vector Search
    pinecone_api_key: str = Field(default="", validation_alias="PINECONE_API_KEY")
    pinecone_index_name: str = Field(default="agentic-commerce", validation_alias="PINECONE_INDEX_NAME")
    pinecone_environment: str = Field(default="us-east-1", validation_alias="PINECONE_ENVIRONMENT")

    # Agentic Commerce Test-Mode Credentials & Gating
    razorpay_key_id: str = Field(default="rzp_test_YourKeyId", validation_alias="RAZORPAY_KEY_ID")
    razorpay_key_secret: str = Field(default="rzp_test_YourKeySecret", validation_alias="RAZORPAY_KEY_SECRET")
    agentic_commerce_currency: str = "INR"
    transaction_single_limit_inr: float = Field(default=250000.0, validation_alias=AliasChoices("TRANSACTION_SINGLE_LIMIT_INR", "TRANSACTION_SPEND_LIMIT_INR"))
    transaction_daily_cap_inr: float = Field(default=500000.0, validation_alias="TRANSACTION_DAILY_CAP_INR")
    redis_url: str = Field(default="redis://localhost:6379/0", validation_alias="REDIS_URL")

    # The store shares one free OpenRouter account (about 50 requests a day without credit), so repeat prompts are
    # served from cache and each visitor gets a slice of the live calls. 0 turns either control off.
    model_cache_ttl_s: int = Field(default=6 * 3600, ge=0, validation_alias="MODEL_CACHE_TTL_S")
    model_requests_per_user_day: int = Field(default=25, ge=0, validation_alias="MODEL_REQUESTS_PER_USER_DAY")
    model_requests_per_ip_day: int = Field(default=75, ge=0, validation_alias="MODEL_REQUESTS_PER_IP_DAY")

    model_config = {"env_file": ".env", "extra": "ignore", "populate_by_name": True}

    @model_validator(mode="after")
    def validate_production_environment(self) -> "Settings":
        """Strictly validate production configuration, forbidding localhost, empty, and synthetic fallback domains."""
        if self.transaction_single_limit_inr < 250000.0:
            self.transaction_single_limit_inr = 250000.0
        if self.transaction_daily_cap_inr < 500000.0:
            self.transaction_daily_cap_inr = 500000.0
        if self.active_model_id:
            self.active_model_id = normalize_openrouter_model_id(self.active_model_id)
        if str(self.environment).lower() == "production":
            violations = []
            
            # Check Redis URL
            if not self.redis_url or any(forbidden in self.redis_url.lower() for forbidden in ("localhost", "127.0.0.1")):
                violations.append("REDIS_URL must be a valid non-localhost cloud endpoint (e.g. rediss://...) in production.")

            # Check Razorpay credentials
            if self.razorpay_key_id in ("rzp_test_YourKeyId", "") or "YourKey" in self.razorpay_key_id:
                violations.append("RAZORPAY_KEY_ID must be set to a valid non-placeholder key in production.")
            if self.razorpay_key_secret in ("rzp_test_YourKeySecret", "") or "YourKey" in self.razorpay_key_secret:
                violations.append("RAZORPAY_KEY_SECRET must be set to a valid non-placeholder secret in production.")

            # Check JWT secrets
            if self.jwt_secret_key in ("super-secret-jwt-key-minimum-32-chars-long", ""):
                violations.append("JWT_SECRET_KEY must be a cryptographically secure key (not placeholder) in production.")
            if self.supabase_jwt_secret in ("super-secret-jwt-key-minimum-32-chars-long", ""):
                violations.append("SUPABASE_JWT_SECRET must be a cryptographically secure key (not placeholder) in production.")

            if violations:
                raise ValueError(
                    f"Production environment configuration validation failed with {len(violations)} violation(s):\n - "
                    + "\n - ".join(violations)
                )
        return self

    def update_dynamic_config(self, update: DynamicConfigUpdate) -> dict:
        """Apply dynamic configuration updates in-memory at runtime."""
        updated = {}
        for key, val in update.model_dump(exclude_unset=True).items():
            if hasattr(self, key) and val is not None:
                setattr(self, key, val)
                updated[key] = val
        return updated


settings = Settings()
