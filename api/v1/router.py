from fastapi import APIRouter
from api.v1.endpoints import agent, health, retrieval, commerce, config, webhooks, resolution, models, orders, stream, auth, mcp, architecture, checkout

api_router = APIRouter()

api_router.include_router(health.router, tags=["Health"])
api_router.include_router(auth.router, prefix="/auth", tags=["Authentication"])
api_router.include_router(config.router, prefix="/config", tags=["Configuration"])
api_router.include_router(commerce.router, prefix="/commerce", tags=["Agentic Commerce"])
api_router.include_router(checkout.router, prefix="/checkout", tags=["Checkout & Multi-Tranche Settlement"])
api_router.include_router(resolution.router, prefix="/commerce/resolution", tags=["Autonomous Retention & Resolution"])
api_router.include_router(webhooks.router, prefix="/webhooks", tags=["Webhooks"])
api_router.include_router(agent.router, prefix="/agents", tags=["Agents"])
api_router.include_router(retrieval.router, prefix="/retrieval", tags=["Retrieval"])
api_router.include_router(models.router, prefix="/models", tags=["LLM Models"])
api_router.include_router(orders.router, prefix="/orders", tags=["Orders"])
api_router.include_router(mcp.router, prefix="/mcp", tags=["Model Context Protocol (MCP)"])
api_router.include_router(architecture.router, prefix="/architecture", tags=["Enterprise AI Architecture"])

api_router.include_router(stream.router, prefix="/stream", tags=["Streaming"])
