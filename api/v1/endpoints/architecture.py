"""
api/v1/endpoints/architecture.py

Public Architecture Teardown and Telemetry Endpoint.
Exposes live telemetry, memory counts, token velocity metrics,
MCP status, and DPO training dataset exports across core enterprise AI engineering subsystems.
"""

import json
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
import logging
import time
from fastapi import APIRouter, HTTPException, Query, status, Depends
from pydantic import BaseModel
from sqlalchemy import func, select

from core.context_assembler import context_assembler
from core.cost_killswitch import cost_killswitch
from core.mcp_server import mcp_server
from core.shadow_router import shadow_router
from core.security import get_verified_caller, get_optional_identity, AuthenticatedIdentity
from core.pii_proxy import pii_proxy
from services.dpo_flywheel import dpo_flywheel
from database.models import AsyncSessionLocal, AgentCheckpointRecord, EpisodicMemoryRecord, SemanticMemoryRecord, AuditRecord

logger = logging.getLogger(__name__)

router = APIRouter()

_DB_COUNTERS_CACHE: Dict[str, int] = {
    "agent_checkpoints": 0,
    "episodic_memories": 0,
    "semantic_memories": 0,
}
_DB_COUNTERS_CACHE_TIME: float = 0.0
_DB_COUNTERS_CACHE_TTL: float = 60.0


async def require_admin_or_api_key(
    caller: AuthenticatedIdentity = Depends(get_verified_caller)
) -> AuthenticatedIdentity:
    """Enforce admin RBAC or valid X-API-Key on internal architecture endpoints."""
    if caller.role in ("admin", "merchant_admin", "system_admin"):
        return caller
    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="Admin privileges or valid X-API-Key required to access internal architecture telemetry and DPO datasets."
    )


async def require_shopper_or_admin(
    caller: AuthenticatedIdentity = Depends(get_verified_caller)
) -> AuthenticatedIdentity:
    """Permit authenticated shoppers, evaluators, buyers, and admins to inspect architecture telemetry."""
    if caller.role in ("admin", "merchant_admin", "system_admin", "shopper", "evaluator", "buyer", "user") or caller.user_id:
        return caller
    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="Authenticated shopper, evaluator, or admin role required."
    )


@router.get("/telemetry", summary="Retrieve Enterprise 12-Pillars Live Telemetry")
async def get_architecture_telemetry(
    caller: Optional[AuthenticatedIdentity] = Depends(get_optional_identity)
) -> Dict[str, Any]:
    """Live system status across all 12 enterprise AI architecture pillars."""
    global _DB_COUNTERS_CACHE, _DB_COUNTERS_CACHE_TIME
    now = time.time()
    if now - _DB_COUNTERS_CACHE_TIME < _DB_COUNTERS_CACHE_TTL and any(_DB_COUNTERS_CACHE.values()):
        db_metrics = dict(_DB_COUNTERS_CACHE)
    else:
        db_metrics = dict(_DB_COUNTERS_CACHE)
        try:
            async with AsyncSessionLocal() as db:
                cp_count = await db.scalar(select(func.count(AgentCheckpointRecord.checkpoint_id))) or 0
                ep_count = await db.scalar(select(func.count(EpisodicMemoryRecord.id))) or 0
                sm_count = await db.scalar(select(func.count(SemanticMemoryRecord.id))) or 0
                db_metrics = {
                    "agent_checkpoints": cp_count,
                    "episodic_memories": ep_count,
                    "semantic_memories": sm_count,
                }
                _DB_COUNTERS_CACHE = dict(db_metrics)
                _DB_COUNTERS_CACHE_TIME = now
        except Exception as e:
            logger.warning(f"Error retrieving architecture telemetry database counts (falling back gracefully): {e}")
            db_metrics = dict(_DB_COUNTERS_CACHE)

    mcp_tools = mcp_server._get_tool_schemas()
    killswitch_metrics = cost_killswitch.get_telemetry_metrics()
    shadow_metrics = await shadow_router.aget_metrics()
    dpo_metrics = await dpo_flywheel.aget_stats()

    return {
        "status": "OPERATIONAL",
        "version": "1.0.0-enterprise",
        "pillars": {
            "1_dynamic_context_assembler": {
                "status": "ACTIVE",
                "max_tokens": context_assembler.budget.max_total_tokens,
                "safety_margin": context_assembler.budget.safety_margin,
                "strategy": "priority_budget_packing_with_lru_pruning"
            },
            "2_checkpointed_react_state_machine": {
                "status": "ACTIVE",
                "persisted_checkpoints_count": db_metrics["agent_checkpoints"],
                "storage_backing": "PostgreSQL (agent_checkpoints) + Redis"
            },
            "3_json_rpc_2_mcp_server": {
                "status": "ACTIVE",
                "protocol": "JSON-RPC 2.0",
                "endpoint": "/api/v1/mcp/rpc",
                "registered_tools_count": len(mcp_tools),
                "registered_prompts_count": len(mcp_server.prompts),
                "registered_resources_count": len(mcp_server.resources)
            },
            "5_self_correcting_rag_crag": {
                "status": "ACTIVE",
                "evaluation_method": "cross_encoder_sigmoid_grading",
                "high_threshold": 0.75,
                "low_threshold": 0.50,
                "fallback": "query_rewriting_and_web_search"
            },
            "6_three_tier_memory_engine": {
                "status": "ACTIVE",
                "l1_working_memory": "Redis Session Scratchpad (TTL 7200s)",
                "l2_episodic_memory_records": db_metrics["episodic_memories"],
                "l3_semantic_memory_facts": db_metrics["semantic_memories"]
            },
            "7_inter_agent_sanitization_proxy": {
                "status": "ACTIVE",
                "rules": ["INSTRUCTION_OVERRIDE", "ROLEPLAY_JAILBREAK", "SYSTEM_OVERRIDE", "SECRET_EXFILTRATION", "DELIMITER_INJECTION"],
                "zero_width_character_filtering": True
            },
            "8_dpo_preference_flywheel": {
                "status": "ACTIVE",
                "collected_preference_pairs": dpo_metrics["total_pairs"],
                "endpoint": "/api/v1/architecture/dpo-dataset"
            },
            "9_token_velocity_cost_killswitch": {
                "status": "ACTIVE",
                "tokens_per_minute": killswitch_metrics["tokens_per_minute"],
                "velocity_limit": killswitch_metrics["max_tokens_per_minute"],
                "active_tier": killswitch_metrics["active_tier"],
                "killswitch_tripped": killswitch_metrics["killswitch_active"]
            },
            "10_shadow_routing_comparator": {
                "status": "ACTIVE",
                "default_shadow_model": shadow_router.default_shadow_model,
                "completed_shadow_comparisons": shadow_metrics["total_shadow_comparisons"]
            },
            "11_bidirectional_pii_proxy": {
                "status": "ACTIVE",
                "redacted_entities": ["EMAIL", "PHONE", "CARD", "PAN", "AADHAAR"],
                "reversible_mapping": True
            },
            "12_public_architecture_teardown": {
                "status": "ACTIVE",
                "docs_url": "/docs",
                "frontend_teardown_route": "/docs"
            }
        }
    }


@router.get("/dpo-dataset", summary="Export Curated DPO Preference Dataset")
async def get_dpo_dataset(
    limit: int = Query(50, ge=1, le=500),
    task_type: Optional[str] = Query(None),
    caller: AuthenticatedIdentity = Depends(require_admin_or_api_key)
) -> List[Dict[str, Any]]:
    """Retrieve collected DPO preference pairs (chosen vs. rejected) with PII tokenized for offline fine-tuning."""
    pairs = await dpo_flywheel.aget_dataset(limit=limit, task_type=task_type)
    scrubbed = []
    for pair in pairs:
        p_dict = dict(pair)
        for key in ("prompt_text", "chosen_response", "rejected_response"):
            val = p_dict.get(key)
            if val and isinstance(val, str):
                tokenized, _ = pii_proxy.tokenize(val)
                p_dict[key] = tokenized
        scrubbed.append(p_dict)
    return scrubbed


@router.get("/message-bus", summary="This shopper's recent agent activity")
async def get_message_bus(
    limit: int = Query(20, ge=1, le=100),
    caller: AuthenticatedIdentity = Depends(require_shopper_or_admin)
) -> List[Dict[str, Any]]:
    """Every tool the agent really ran for the caller, oldest first. Scoped to the caller: the steps describe their orders."""
    uid = caller.user_id or caller.sub
    async with AsyncSessionLocal() as db:
        rows = (await db.execute(
            select(AgentCheckpointRecord).where(AgentCheckpointRecord.user_id == uid)
            .order_by(AgentCheckpointRecord.created_at.desc()).limit(limit))).scalars().all()
    messages = []
    for cp in reversed(rows):
        state = json.loads(cp.state_json) if isinstance(cp.state_json, str) else (cp.state_json or {})
        step = next((s for s in reversed(state.get("react_trace") or []) if s.get("latency_ms") is not None), None)
        if not step:
            continue
        messages.append({
            "id": cp.checkpoint_id,
            "from": "assistant",
            "to": step.get("action"),
            "method": step.get("action"),
            "params": {"why": step.get("thought") or "", "took_ms": step.get("latency_ms"), "result": step.get("observation_summary") or ""},
            "status": "success" if step.get("status") == "completed" else "error",
            "timestamp": cp.created_at.isoformat() if cp.created_at else None,
        })
    return messages
