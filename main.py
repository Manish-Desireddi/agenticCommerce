import sys
import os
import uuid

# Strict environment enforcement: Ensure application runs within a virtual environment
if sys.prefix == sys.base_prefix:
    raise EnvironmentError("Application must be run strictly within an isolated virtual environment (e.g. .venv). Execute 'python -m venv .venv' and activate it.")
import asyncio
from contextlib import asynccontextmanager
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from api.middleware import ObservabilityMiddleware, RateLimitMiddleware
from api.v1.router import api_router
from core.config import settings
from core.redis_bus import redis_bus
from core.telemetry import setup_telemetry, logger
from core.mcp_client import mcp_client

# Initialize logging based on debug flag or CLI arguments
debug_flag = "--debug" in sys.argv or settings.debug
setup_telemetry(debug_mode=debug_flag)


async def _recurring_mandate_runner():
    """Autonomous Background Mandate Executor executing due standing orders."""
    from core.tasks import execute_due_mandates_job
    await asyncio.sleep(5)  # Initial boot delay
    while True:
        try:
            await execute_due_mandates_job()
        except asyncio.CancelledError:
            break
        except Exception as e:
            logger.error(f"Background mandate execution failed: {e}")
        try:
            await asyncio.sleep(60)  # Check every 60 seconds
        except asyncio.CancelledError:
            break


async def _keep_render_awake():
    """Periodically ping backend health endpoint every 10 minutes to prevent platform spin-down and maintain warm state."""
    import httpx
    target_url = os.environ.get("RENDER_EXTERNAL_URL") or os.environ.get("RENDER_SERVICE_URL") or "https://agentic-commerce-server.onrender.com"
    health_endpoint = f"{target_url.rstrip('/')}/api/v1/health/live"
    
    # Initial delay before starting recurring ping loop
    await asyncio.sleep(60)
    while True:
        try:
            async with httpx.AsyncClient(timeout=10.0) as client:
                res = await client.get(health_endpoint)
                logger.debug(f"Render keep-alive ping status: {res.status_code}")
        except asyncio.CancelledError:
            break
        except Exception as e:
            logger.debug(f"Render keep-alive ping non-fatal notice: {e}")
        
        try:
            await asyncio.sleep(600)  # 10 minutes
        except asyncio.CancelledError:
            break


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Register event loop exception handler to filter benign closed transport / SSLProtocol tracebacks
    loop = asyncio.get_running_loop()
    default_loop_handler = loop.get_exception_handler()

    def tls_closed_transport_filter(loop, context):
        message = context.get("message", "")
        exc = context.get("exception")
        exc_str = str(exc) if exc else ""
        if "SSLProtocol" in message or "SSL handshake failed" in message or "TCPTransport closed=True" in exc_str:
            logger.debug(f"Filtered benign transport disconnection: {message or exc_str}")
            return
        if default_loop_handler:
            default_loop_handler(loop, context)
        else:
            loop.default_exception_handler(context)

    loop.set_exception_handler(tls_closed_transport_filter)

    from core.config import normalize_openrouter_model_id
    normalized_active = normalize_openrouter_model_id(settings.active_model_id)

    logger.info(f"Starting {settings.app_name} v{settings.app_version}")
    logger.info(f"Active Model: {normalized_active} (Configured: {settings.active_model_id}, Default: {settings.openrouter_default_model})")
    logger.info(f"Environment: {settings.environment} | Debug: {debug_flag}")
    
    # Initialize ASGI pub/sub stream
    await redis_bus.connect()
    if redis_bus.connected:
        logger.info("Connected to Redis Broadcaster")
    
    # Load model weights or validate embedding configuration at startup
    db_url = str(getattr(settings, "database_url", "") or os.environ.get("DATABASE_URL", "")).lower()
    is_postgres = "postgresql" in db_url
    if not is_postgres and getattr(settings, "environment", "") != "production":
        from retrieval.embeddings import embedding_engine
        embedding_engine.initialize()
    else:
        logger.info("PostgreSQL production retrieval active: omitting eager in-memory embedding weights to keep boot RSS < 180MB.")

    # Start Keep-Alive Warm-State Background Daemon
    keep_alive_task = asyncio.create_task(_keep_render_awake())
    db_warm_task = None
    search_warm_task = None
    if is_postgres:
        from database.models import keep_pool_warm
        db_warm_task = asyncio.create_task(keep_pool_warm())
        if settings.environment != "test":
            from api.v1.endpoints.commerce.facet_retrieval import keep_search_warm
            search_warm_task = asyncio.create_task(keep_search_warm())

    # Start Autonomous Background Mandate Executor
    mandate_task = asyncio.create_task(_recurring_mandate_runner())
    from core.tasks import queue_recovery_loop
    queue_task = asyncio.create_task(queue_recovery_loop())

    # Initialize persistent MCP HTTP client pool
    await mcp_client.initialize_client()

    # Destructive demo/orphan order cleanup lives in scripts/purge_demo_orders.py; boot must never delete ledger rows.
    try:
        from database.models import AsyncSessionLocal
        from sqlalchemy import text
        async with AsyncSessionLocal() as session:
            # Idempotent backfill of public.product_costs for non-perishable SKUs
            await session.execute(text("""
                INSERT INTO product_costs (product_id, cost_inr, unit_cost_inr, source, updated_by, updated_at)
                SELECT id, ROUND((price_inr * 0.72)::numeric, 2), ROUND((price_inr * 0.72)::numeric, 2), 'catalog_seed', 'system', NOW()
                FROM products
                WHERE category NOT IN ('Dairy', 'Bakery')
                ON CONFLICT (product_id) DO NOTHING;
            """))
            await session.commit()
            logger.info("Synchronized product_costs.")
    except Exception as cleanup_err:
        logger.debug(f"Startup maintenance non-fatal notice: {cleanup_err}")

    import gc
    gc.collect()

    yield
    
    keep_alive_task.cancel()
    if db_warm_task:
        db_warm_task.cancel()
    if search_warm_task:
        search_warm_task.cancel()
    mandate_task.cancel()
    queue_task.cancel()
    try:
        await keep_alive_task
    except asyncio.CancelledError:
        pass
    try:
        await mandate_task
    except asyncio.CancelledError:
        pass

    await mcp_client.close()
    await redis_bus.disconnect()
    logger.info(f"Shutting down {settings.app_name}")


app = FastAPI(
    title=settings.app_name,
    version=settings.app_version,
    description="Agentic Commerce API Platform backed by OpenRouter Cloud LLM Inference",
    docs_url="/docs",
    redoc_url="/redoc",
    lifespan=lifespan
)

# 1. Inner Middlewares
app.add_middleware(ObservabilityMiddleware)
app.add_middleware(RateLimitMiddleware, rate_limit=100, window=60)
from core.model_selection import ModelSelectionMiddleware
app.add_middleware(ModelSelectionMiddleware)
from core.model_budget import ClientIPMiddleware
app.add_middleware(ClientIPMiddleware)

# 2. Outermost Middleware: CORSMiddleware must wrap all inner layers
# Exact origins only: a *.vercel.app regex with credentials trusts every Vercel tenant.
cors_origins = list(dict.fromkeys([
    "https://agentic-commerce-server.vercel.app",
    settings.frontend_url.rstrip("/"),
    "https://frontend-sigma-three-65.vercel.app",
    "https://agentic-commerce.vercel.app",
    "http://localhost:3000",
    "http://127.0.0.1:3000"
]))

app.add_middleware(
    CORSMiddleware,
    allow_origins=cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["X-Process-Time-Ms", "X-Error-Id"]
)

@app.api_route("/", methods=["GET", "HEAD"], summary="Service Root Health Ping")
async def root_health():
    return {
        "status": "ok",
        "service": "agentic-commerce-api",
        "version": settings.app_version,
        "environment": settings.environment
    }


# Include Routers
app.include_router(api_router, prefix=settings.api_prefix)

from typing import Optional

@app.get(f"{settings.api_prefix}/retrieval/graph", summary="Multi-Hop Dynamic Knowledge Graph Subgraph")
async def retrieval_graph_endpoint(query: Optional[str] = None, product_id: Optional[str] = None, category: Optional[str] = None):
    from retrieval.knowledge_graph import ecommerce_knowledge_graph
    return ecommerce_knowledge_graph.query_subgraph(query=query or "", product_id=product_id, category=category)

from fastapi import Request
from fastapi.responses import JSONResponse
import traceback

from core.model_rotation import AgentUnavailable


@app.exception_handler(AgentUnavailable)
async def agent_unavailable_handler(request: Request, exc: AgentUnavailable):
    # 424 rather than 503: the store is up, only the AI it depends on could not answer. 503 would raise the
    # frontend's site-wide outage banner.
    logger.warning("agent unavailable on %s: %s attempts=%s", request.url.path, exc.error_code, exc.attempts)
    headers = {"X-Error-Code": exc.error_code}
    if exc.retry_after_s:
        headers["Retry-After"] = str(max(1, round(exc.retry_after_s)))
    return JSONResponse(status_code=424, headers=headers, content={
        "detail": exc.customer_message, "code": exc.error_code, "retry_after_s": exc.retry_after_s,
        "attempts": exc.attempts,
    })


@app.exception_handler(Exception)
async def global_exception_handler(request: Request, exc: Exception):
    error_id = uuid.uuid4().hex[:12]
    logger.error(f"Unhandled exception [{error_id}] on {request.method} {request.url.path}: {exc}\n{traceback.format_exc()}")

    # ServerErrorMiddleware sits outside CORSMiddleware, so 500s need CORS headers added here.
    origin = request.headers.get("origin")
    headers = {"X-Error-Id": error_id}
    if origin:
        if origin in cors_origins:
            headers["Access-Control-Allow-Origin"] = origin
            headers["Access-Control-Allow-Credentials"] = "true"
            headers["Access-Control-Allow-Headers"] = "*"
            headers["Access-Control-Allow-Methods"] = "*"

    return JSONResponse(
        status_code=500,
        content={"detail": "Internal server error", "error_id": error_id},
        headers=headers
    )


if __name__ == "__main__":
    import uvicorn
    import multiprocessing
    import asyncio
    
    if sys.platform == 'win32':
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    
    # Calculate optimal workers for production scalability
    workers = 1 if settings.debug else (multiprocessing.cpu_count() * 2) + 1
    
    uvicorn.run(
        "main:app",
        host=settings.backend_host,
        port=settings.backend_port,
        reload=settings.debug,
        workers=1
    )
