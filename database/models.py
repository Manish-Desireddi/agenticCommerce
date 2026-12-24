import logging
import os
import json
from datetime import datetime, timezone
from typing import AsyncGenerator
from urllib.parse import urlparse, parse_qs, urlencode, urlunparse, quote_plus
from dotenv import load_dotenv
from sqlalchemy import Column, String, Float, Integer, Boolean, DateTime, create_engine, select, text, JSON, UniqueConstraint, ForeignKey
from sqlalchemy.types import TypeDecorator
from sqlalchemy.dialects.postgresql import JSONB
from pgvector.sqlalchemy import Vector
from sqlalchemy.orm import declarative_base, sessionmaker, synonym, validates
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker, AsyncSession
from sqlalchemy.pool import QueuePool, NullPool

load_dotenv()

Base = declarative_base()


class SafeJSON(TypeDecorator):
    """Transparent JSON/JSONB serializer that safely accepts either dict or JSON string."""
    impl = JSON
    cache_ok = True

    def load_dialect_impl(self, dialect):
        if dialect.name == "postgresql":
            return dialect.type_descriptor(JSONB())
        return dialect.type_descriptor(JSON())

    def process_bind_param(self, value, dialect):
        if value is None:
            return {}
        if isinstance(value, str):
            try:
                return json.loads(value)
            except Exception:
                return {}
        return value

    def process_result_value(self, value, dialect):
        return value if value is not None else {}

class OrderRecord(Base):
    __tablename__ = 'orders'

    order_id = Column(String, primary_key=True)
    user_id = Column(String, index=True, nullable=False)
    customer_email = Column(String, index=True)
    product_id = Column(String)
    amount_inr = Column(Float)
    total_amount_inr = Column(Float, nullable=True)
    list_price_inr = Column(Float, nullable=True)
    discount_source = Column(String(64), nullable=True, default="NONE")
    quantity = Column(Integer, default=1)
    order_date = Column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))
    status = Column(String, default="PAID")
    delivery_status = Column(String, default="DELIVERED")
    resolution_status = Column(String, default="DELIVERED")
    razorpay_payment_id = Column(String, nullable=True)
    # Gateway webhooks identify the order by Razorpay's id, not ours; without it a capture can't be matched.
    razorpay_order_id = Column(String, nullable=True, index=True)
    delivered_at = Column(DateTime(timezone=True), nullable=True)


class WebhookEventRecord(Base):
    """One row per gateway event id. The PK insert shares the order update's transaction, so a redelivered
    event is a no-op, and UNMATCHED rows are the queue for reconciling captures with no local order."""
    __tablename__ = 'webhook_events'

    event_id = Column(String(128), primary_key=True)
    event_type = Column(String(64), nullable=False)
    gateway_order_id = Column(String(64), nullable=True, index=True)
    gateway_payment_id = Column(String(64), nullable=True, index=True)
    order_id = Column(String, nullable=True, index=True)
    outcome = Column(String(32), nullable=False)
    received_at = Column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False)

class OrderTrancheRecord(Base):
    __tablename__ = 'order_tranches'

    id = Column(String, primary_key=True)
    order_id = Column(String, ForeignKey("orders.order_id", ondelete="CASCADE"), index=True, nullable=False)
    tranche_index = Column(Integer, nullable=False)
    amount_inr = Column(Float, nullable=False)
    razorpay_order_id = Column(String, nullable=True)
    razorpay_payment_id = Column(String, nullable=True)
    status = Column(String, default="SETTLED")
    verified_at = Column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))
    due_date = Column(DateTime(timezone=True), nullable=True)

    __table_args__ = (
        UniqueConstraint('order_id', 'tranche_index', name='uq_order_tranche_index'),
    )

class AuditRecord(Base):
    __tablename__ = 'audit_trail'

    audit_id = Column(String, primary_key=True)
    user_id = Column(String, index=True, nullable=False, default="default_user")
    order_id = Column(String, index=True)
    timestamp = Column(String)
    product_id = Column(String)
    customer_email = Column(String, index=True)
    claim_type = Column(String)
    claim_reason = Column(String)
    days_since_delivery = Column(Integer)
    matched_policy_id = Column(String)
    policy_title = Column(String)
    decision = Column(String)
    action_executed = Column(String)
    financial_amount_inr = Column(Float)
    agentic_commerce_reference_id = Column(String)
    reasoning_summary = Column(String)
    # Gating & Checkout fields
    action = Column(String)
    gate_decision = Column(String)
    policy_checks = Column("policy_checks", JSON().with_variant(JSONB, "postgresql"), default=dict)
    prompt_version_tag = Column(String(64), nullable=True)

    @validates("policy_checks")
    def validate_policy_checks(self, key, value):
        if value is None:
            return {}
        if isinstance(value, str):
            import json
            try:
                return json.loads(value)
            except Exception:
                return {"raw": value}
        if isinstance(value, dict):
            return value
        return dict(value)
    amount_inr = Column(Float)

class CartRecord(Base):
    __tablename__ = 'carts'

    id = Column(String, primary_key=True)
    user_id = Column(String, index=True, nullable=False)
    items = Column("items", JSON().with_variant(JSONB, "postgresql"), default=list)
    created_at = Column(DateTime(timezone=True))
    updated_at = Column(DateTime(timezone=True))

    @property
    def items_json(self):
        import json
        if isinstance(self.items, str):
            return self.items
        return json.dumps(self.items if self.items is not None else [])

    @items_json.setter
    def items_json(self, value):
        import json
        if isinstance(value, str):
            try:
                self.items = json.loads(value)
            except Exception:
                self.items = []
        elif isinstance(value, list):
            self.items = value
        else:
            self.items = []

class UserSettingRecord(Base):
    __tablename__ = 'user_settings'

    user_id = Column(String(128), primary_key=True)
    full_name = Column(String(255), nullable=True)
    phone = Column(String(32), nullable=True)
    shipping_address = Column(String(512), nullable=True)
    loyalty_tier = Column(String(32), default="standard")
    openrouter_api_key = Column(String(255), nullable=True)
    single_limit_inr = Column(Float, default=250000.0)
    daily_cap_inr = Column(Float, default=500000.0)
    store_credit_balance_inr = Column(Float, nullable=False, default=0.0)
    settings = Column("settings", JSON().with_variant(JSONB, "postgresql"), default=dict)
    created_at = Column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))
    updated_at = Column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), onupdate=lambda: datetime.now(timezone.utc))

UserSettingsRecord = UserSettingRecord


class StoreCreditLedgerRecord(Base):
    __tablename__ = 'store_credit_ledger'

    id = Column(String(64), primary_key=True)
    voucher_code = synonym("id")
    user_id = Column(String(128), nullable=False, index=True)
    amount_inr = Column(Float, nullable=False)
    transaction_type = Column(String(32), nullable=False)  # 'CREDIT', 'DEBIT'
    reference_id = Column(String(128), nullable=True)  # audit_id, order_id, voucher_code
    notes = Column(String(512), nullable=True)
    created_at = Column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))


class AgentCheckpointRecord(Base):
    __tablename__ = 'agent_checkpoints'

    checkpoint_id = Column(String(64), primary_key=True)
    id = synonym("checkpoint_id")
    task_id = Column(String(64), index=True, nullable=False)
    user_id = Column(String(128), index=True, nullable=False)
    step = Column(Integer, nullable=False)
    state_json = Column("state_json", String, default="{}")
    created_at = Column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))


class EpisodicMemoryRecord(Base):
    __tablename__ = 'episodic_memories'

    id = Column(String(64), primary_key=True)
    memory_id = synonym("id")
    user_id = Column(String(128), index=True, nullable=False)
    session_id = Column(String(64), index=True, nullable=True)
    interaction_type = Column(String(64), nullable=False)  # 'query', 'purchase', 'claim', 'negotiation'
    content = Column(String, nullable=False)
    metadata_json = Column("metadata_json", String, default="{}")
    prompt_version_tag = Column(String(64), nullable=True)
    created_at = Column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))


class SemanticMemoryRecord(Base):
    __tablename__ = 'semantic_memories'

    id = Column(String(64), primary_key=True)
    memory_id = synonym("id")
    concept = Column(String(255), index=True, nullable=False)
    user_id = Column(String(128), index=True, nullable=False)
    fact = Column(String, nullable=False)
    confidence = Column(Float, default=1.0)
    embedding = Column(Vector(384), nullable=True)
    updated_at = Column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), onupdate=lambda: datetime.now(timezone.utc))


class DPOPreferencePairRecord(Base):
    __tablename__ = 'dpo_preference_pairs'

    id = Column(String(64), primary_key=True)
    pair_id = synonym("id")
    task_type = Column(String(64), index=True, nullable=False)  # 'negotiation', 'resolution', 'search'
    prompt = Column(String, nullable=False)
    chosen_response = Column(String, nullable=False)
    rejected_response = Column(String, nullable=False)
    user_feedback = Column(String, nullable=True)  # thumbs_up, thumbs_down, manual_override
    metadata_json = Column("metadata_json", String, default="{}")
    prompt_version_tag = Column(String(64), nullable=True)
    created_at = Column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))

DPOPreferenceRecord = DPOPreferencePairRecord


class ShadowComparisonRecord(Base):
    __tablename__ = 'shadow_comparisons'

    id = Column(String(64), primary_key=True)
    comparison_id = synonym("id")
    request_id = Column(String(64), index=True, nullable=False)
    primary_model = Column(String(64), nullable=False)
    shadow_model = Column(String(64), nullable=False)
    prompt = Column(String, nullable=False)
    primary_output = Column(String, nullable=False)
    shadow_output = Column(String, nullable=False)
    primary_latency_ms = Column(Float, nullable=False)
    shadow_latency_ms = Column(Float, nullable=False)
    similarity_score = Column(Float, nullable=True)
    created_at = Column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))

class KnowledgeEmbeddingRecord(Base):
    __tablename__ = 'knowledge_embeddings'

    id = Column(String, primary_key=True)
    content = Column(String, nullable=False)
    metadata_json = Column("metadata", SafeJSON, default=dict)
    embedding = Column(Vector(384))
    created_at = Column(DateTime(timezone=True))
    updated_at = Column(DateTime(timezone=True))

class PolicyEmbeddingRecord(Base):
    __tablename__ = 'policy_embeddings'

    id = Column(String, primary_key=True)
    policy_id = Column(String, nullable=False)
    title = Column(String, nullable=False)
    rule_text = Column(String, nullable=False)
    metadata_json = Column("metadata", SafeJSON, default=dict)
    embedding = Column(Vector(384))
    created_at = Column(DateTime(timezone=True))

class ProductRecord(Base):
    __tablename__ = 'products'

    id = Column(String, primary_key=True)
    sku = Column(String)
    title = Column(String, nullable=False)
    category = Column(String, nullable=False, index=True)
    price_inr = Column(Float, nullable=False)
    description = Column(String)
    stock_quantity = Column(Integer, default=15, nullable=False)
    in_stock = Column(Boolean, default=True)
    embedding = Column(Vector(384))
    metadata_json = Column("metadata", SafeJSON, default=dict)
    created_at = Column(DateTime(timezone=True))
    updated_at = Column(DateTime(timezone=True))


class ProductCostRecord(Base):
    """Confidential per-SKU unit cost. No row => no negotiable floor (fail-closed)."""
    __tablename__ = 'product_costs'

    product_id = Column(String, ForeignKey("products.id", ondelete="CASCADE"), primary_key=True)
    cost_inr = Column(Float, nullable=False)
    unit_cost_inr = Column(Float, nullable=True)
    source = Column(String, nullable=False, default="merchant_admin")
    updated_by = Column(String, nullable=True)
    updated_at = Column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))


class SagaStateRecord(Base):
    __tablename__ = 'saga_states'

    saga_id = Column(String(64), primary_key=True)
    id = synonym("saga_id")
    order_id = Column(String(64), nullable=True, index=True)
    user_id = Column(String(128), nullable=True, index=True)
    status = Column(String(32), default="PENDING", nullable=False)  # PENDING, RUNNING, EXECUTED, COMPLETED, COMPENSATING, ROLLED_BACK, FAILED
    current_step = Column(String(64), nullable=True)
    steps_json = Column("steps_json", String, default="[]")
    receipt_json = Column("receipt_json", String, default="{}")
    error = Column(String, nullable=True)
    created_at = Column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))
    updated_at = Column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), onupdate=lambda: datetime.now(timezone.utc))


class MandateRecord(Base):
    __tablename__ = 'mandates'

    mandate_id = Column(String(64), primary_key=True)
    id = synonym("mandate_id")
    user_id = Column(String(128), nullable=False, index=True)
    product_id = Column(String(64), nullable=False, index=True)
    product_title = Column(String(255), nullable=True)
    quantity = Column(Integer, nullable=False, default=1)
    frequency_days = Column(Integer, nullable=False, default=30)
    unit_price_inr = Column(Float, nullable=False)
    discount_pct = Column(Float, nullable=False, default=10.0)
    max_amount_inr = Column(Float, nullable=False)
    razorpay_token_id = Column(String(128), nullable=True)
    idempotency_hash = Column(String(128), unique=True, nullable=False)
    status = Column(String(32), nullable=False, default='ACTIVE')  # ACTIVE, PAUSED, CANCELLED
    next_execution_at = Column(DateTime(timezone=True), nullable=False)
    last_executed_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))
    updated_at = Column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), onupdate=lambda: datetime.now(timezone.utc))

DATABASE_URL = os.environ.get("DATABASE_URL")

if not DATABASE_URL:
    raise EnvironmentError("DATABASE_URL environment variable is not set. A managed PostgreSQL database (Neon, Supabase, or RDS) must be configured.")

# Disallow local SQLite fallback in production serverless environments
if "sqlite" in DATABASE_URL.lower():
    is_test_env = os.environ.get("ENVIRONMENT") == "test" or "PYTEST_CURRENT_TEST" in os.environ
    if not is_test_env:
        raise ValueError("Local SQLite is disallowed in production serverless environments. Please configure a managed PostgreSQL DATABASE_URL.")

if "@" in DATABASE_URL and DATABASE_URL.count("@") > 1 and "://" in DATABASE_URL:
    prefix, remainder = DATABASE_URL.split("://", 1)
    auth_part, host_part = remainder.rsplit("@", 1)
    if ":" in auth_part:
        user_part, pwd_part = auth_part.split(":", 1)
        DATABASE_URL = f"{prefix}://{user_part}:{quote_plus(pwd_part)}@{host_part}"

parsed_url = urlparse(DATABASE_URL)
query_params = parse_qs(parsed_url.query)

# Check SSL requirements from URL or cloud hosts
has_ssl = "sslmode" in query_params or "ssl" in query_params
is_cloud_postgres = any(host in (parsed_url.netloc or "") for host in ("neon.tech", "supabase.co", "render.com", "pooler.supabase.com"))
use_ssl = has_ssl or is_cloud_postgres

# ---------------------------------------------------------
# Synchronous Engine & Session Factory (Legacy Compatibility)
# ---------------------------------------------------------
if DATABASE_URL.startswith("sqlite"):
    sync_db_url = DATABASE_URL.replace("sqlite+aiosqlite://", "sqlite://")
    async_db_url = sync_db_url.replace("sqlite://", "sqlite+aiosqlite://")
else:
    sync_scheme = parsed_url.scheme
    if sync_scheme.startswith("postgresql+asyncpg") or sync_scheme.startswith("postgres"):
        try:
            import psycopg
            sync_scheme = "postgresql+psycopg"
        except ImportError:
            sync_scheme = "postgresql+psycopg2"

    sync_db_url = urlunparse((
        sync_scheme,
        parsed_url.netloc,
        parsed_url.path,
        parsed_url.params,
        parsed_url.query,
        parsed_url.fragment
    ))

sync_connect_args = {"connect_timeout": 5}
if use_ssl and "sqlite" not in sync_db_url:
    sync_connect_args["sslmode"] = "require"

if "sqlite" in sync_db_url:
    engine = create_engine(sync_db_url, pool_pre_ping=True)
elif os.environ.get("DB_USE_NULLPOOL") == "1":
    engine = create_engine(
        sync_db_url,
        poolclass=NullPool,
        pool_pre_ping=True,
        connect_args=sync_connect_args
    )
else:
    # NullPool opened a fresh TLS + Supavisor connection for every sync query (catalog lookups, gating), about
    # 1-1.5s each from the backend's region. Kept small: with the async pool (3 + 5) it stays under the free
    # tier's 15 pooled connections per database.
    engine = create_engine(
        sync_db_url,
        pool_size=2,
        max_overflow=2,
        pool_pre_ping=True,
        pool_recycle=900,
        connect_args=sync_connect_args
    )

SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

def seed_demo_orders_if_needed(session):
    """Deprecated: Fake demo orders purged in favor of authentic purchased orders."""
    pass


MIGRATION_STATEMENTS = [
    "SET lock_timeout = '3s';",
    "ALTER TABLE IF EXISTS orders ALTER COLUMN user_id TYPE VARCHAR(128) USING user_id::VARCHAR;",
    "ALTER TABLE IF EXISTS audit_trail ALTER COLUMN user_id TYPE VARCHAR(128) USING user_id::VARCHAR;",
    "ALTER TABLE IF EXISTS carts ALTER COLUMN user_id TYPE VARCHAR(128) USING user_id::VARCHAR;",
    "ALTER TABLE IF EXISTS user_settings ALTER COLUMN user_id TYPE VARCHAR(128) USING user_id::VARCHAR;",
    "ALTER TABLE IF EXISTS user_settings ADD COLUMN IF NOT EXISTS full_name VARCHAR(255) DEFAULT 'Enterprise Buyer';",
    "ALTER TABLE IF EXISTS user_settings ADD COLUMN IF NOT EXISTS phone VARCHAR(32);",
    "ALTER TABLE IF EXISTS user_settings ADD COLUMN IF NOT EXISTS shipping_address VARCHAR(512);",
    "ALTER TABLE IF EXISTS user_settings ADD COLUMN IF NOT EXISTS loyalty_tier VARCHAR(32) DEFAULT 'standard';",
    "ALTER TABLE IF EXISTS user_settings ADD COLUMN IF NOT EXISTS openrouter_api_key VARCHAR(255);",
    "ALTER TABLE IF EXISTS user_settings ADD COLUMN IF NOT EXISTS single_limit_inr DOUBLE PRECISION DEFAULT 50000.0;",
    "ALTER TABLE IF EXISTS user_settings ADD COLUMN IF NOT EXISTS daily_cap_inr DOUBLE PRECISION DEFAULT 100000.0;",
    "ALTER TABLE IF EXISTS user_settings ADD COLUMN IF NOT EXISTS store_credit_balance_inr DOUBLE PRECISION DEFAULT 0.0;",
    "ALTER TABLE IF EXISTS products ADD COLUMN IF NOT EXISTS stock_quantity INTEGER NOT NULL DEFAULT 15;",
    "ALTER TABLE IF EXISTS orders ADD COLUMN IF NOT EXISTS razorpay_order_id VARCHAR;",
]

def check_and_seed_catalog_if_needed(session):
    """Seed catalog products if table has fewer than 100 rows."""
    try:
        from database.models import ProductRecord
        count = session.query(ProductRecord).count()
        if count < 100:
            import asyncio
            from scripts.seed_cloud_catalog import seed_cloud_catalog
            asyncio.run(seed_cloud_catalog(count=1200, embed_top=100))
    except Exception as e:
        import logging
        logging.getLogger("uvicorn").warning(f"Catalog auto-seed check skipped: {e}")

def init_db():
    Base.metadata.create_all(bind=engine)
    if "postgres" in str(engine.url):
        try:
            with engine.connect() as conn:
                for stmt in MIGRATION_STATEMENTS:
                    try:
                        conn.execute(text(stmt))
                        conn.commit()
                    except Exception:
                        pass
        except Exception:
            pass
    elif "sqlite" in str(engine.url):
        try:
            with engine.connect() as conn:
                try:
                    conn.execute(text("ALTER TABLE user_settings ADD COLUMN store_credit_balance_inr FLOAT DEFAULT 0.0;"))
                    conn.commit()
                except Exception:
                    pass
                try:
                    conn.execute(text("ALTER TABLE products ADD COLUMN stock_quantity INTEGER DEFAULT 15;"))
                    conn.commit()
                except Exception:
                    pass
                try:
                    conn.execute(text("ALTER TABLE product_costs ADD COLUMN unit_cost_inr FLOAT;"))
                    conn.commit()
                except Exception:
                    pass
                try:
                    conn.execute(text("ALTER TABLE orders ADD COLUMN razorpay_order_id VARCHAR;"))
                    conn.commit()
                except Exception:
                    pass
        except Exception:
            pass

    try:
        with SessionLocal() as session:
            seed_demo_orders_if_needed(session)
            check_and_seed_catalog_if_needed(session)
    except Exception:
        pass

# ---------------------------------------------------------
# Asynchronous SQLAlchemy 2.0 Engine & Session Factory
# ---------------------------------------------------------
if not DATABASE_URL.startswith("sqlite"):
    # For asyncpg, strip sslmode from query parameters to prevent unexpected keyword argument error
    async_query = {k: v for k, v in query_params.items() if k not in ("sslmode", "ssl")}
    async_query_str = urlencode(async_query, doseq=True)

    async_scheme = parsed_url.scheme
    if async_scheme in ("postgresql", "postgres"):
        async_scheme = "postgresql+asyncpg"

    async_db_url = urlunparse((
        async_scheme,
        parsed_url.netloc,
        parsed_url.path,
        parsed_url.params,
        async_query_str,
        parsed_url.fragment
    ))

async_connect_args = {
    "timeout": 15.0,
    "statement_cache_size": 0,
    "prepared_statement_cache_size": 0,
}
if use_ssl and "sqlite" not in async_db_url:
    async_connect_args["ssl"] = "require"

is_pooler = "pooler.supabase.com" in async_db_url or ":6543" in async_db_url

if "sqlite" in async_db_url:
    async_engine = create_async_engine(
        async_db_url,
        echo=False,
        pool_pre_ping=True,
        pool_recycle=180
    )
elif is_pooler and os.environ.get("DB_USE_NULLPOOL") == "1":
    async_engine = create_async_engine(
        async_db_url,
        poolclass=NullPool,
        pool_pre_ping=True,
        pool_recycle=180,
        echo=False,
        connect_args=async_connect_args
    )
elif is_pooler:
    # NullPool opened a fresh TLS connection per query (~1-2s from Render, every DB touch). The statement
    # cache is already disabled in connect_args, so a small client-side pool is safe behind Supavisor.
    async_engine = create_async_engine(
        async_db_url,
        pool_size=3,
        max_overflow=5,
        pool_pre_ping=True,
        # A 120s recycle made the first query after a quiet spell pay a fresh TLS + Supavisor handshake (1.5-5s).
        # pre_ping already drops connections the pooler closed, and keep_pool_warm keeps one connection hot.
        pool_recycle=900,
        echo=False,
        connect_args=async_connect_args
    )
else:
    async_engine = create_async_engine(
        async_db_url,
        pool_size=2,
        max_overflow=2,
        pool_pre_ping=True,
        pool_recycle=180,
        echo=False,
        connect_args=async_connect_args
    )

AsyncSessionLocal = async_sessionmaker(
    bind=async_engine,
    class_=AsyncSession,
    expire_on_commit=False,
    autoflush=False
)

async def keep_pool_warm(interval_s: float = 60.0) -> None:
    """Touch the pool on an interval so a pooled connection stays open between requests on a quiet demo."""
    import asyncio
    from sqlalchemy import text as _text
    while True:
        try:
            await asyncio.sleep(interval_s)
            async with AsyncSessionLocal() as session:
                await session.execute(_text("SELECT 1"))
        except asyncio.CancelledError:
            break
        except Exception as exc:
            logging.getLogger(__name__).debug("db keepalive failed: %s", type(exc).__name__)


async def get_async_db() -> AsyncGenerator[AsyncSession, None]:
    """FastAPI async dependency yielding an AsyncSession."""
    async with AsyncSessionLocal() as session:
        try:
            yield session
        finally:
            await session.close()

async def init_async_db():
    """Asynchronously initialize database schema tables."""
    async with async_engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
        if "postgres" in str(async_engine.url):
            for stmt in MIGRATION_STATEMENTS:
                try:
                    await conn.execute(text(stmt))
                except Exception:
                    pass
        elif "sqlite" in str(async_engine.url):
            try:
                await conn.execute(text("ALTER TABLE product_costs ADD COLUMN unit_cost_inr FLOAT;"))
            except Exception:
                pass
