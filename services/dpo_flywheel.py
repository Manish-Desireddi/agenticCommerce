"""
services/dpo_flywheel.py

Pillar 8: Direct Preference Optimization (DPO) Feedback Flywheel.
Captures and curates paired model outputs (chosen vs. rejected) across
autonomous negotiations, claim resolutions, and user feedback loops for continuous alignment.
Decoupled async and sync database operations eliminating cross-thread AsyncSessionLocal hazards.
"""

from __future__ import annotations

import asyncio
import json
import logging
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from database.models import AsyncSessionLocal, SessionLocal, DPOPreferencePairRecord
from sqlalchemy import select, func
from core.telemetry import log_debug_telemetry

logger = logging.getLogger(__name__)


def _run_async(coro):
    """Safely executes or schedules a coroutine without ThreadPoolExecutor cross-thread event-loop hazards."""
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        loop = None

    if loop and loop.is_running():
        return asyncio.create_task(coro)
    return asyncio.run(coro)


class DPOFlywheelService:
    """
    Manages continuous collection and curation of DPO preference pairs
    backed by asynchronous PostgreSQL sessions (AsyncSessionLocal) for async callers
    and isolated synchronous sessions (SessionLocal) for sync callers.
    """

    @staticmethod
    async def arecord_preference_pair(
        task_type: str,
        prompt: str,
        chosen_response: str,
        rejected_response: str,
        user_feedback: Optional[str] = "aligned",
        metadata: Optional[Dict[str, Any]] = None
    ) -> str:
        """Asynchronously record a curated preference pair for offline model alignment with PII scrubbed on write."""
        from core.pii_proxy import pii_proxy
        clean_prompt, _ = pii_proxy.tokenize(prompt) if prompt else ("", {})
        clean_chosen, _ = pii_proxy.tokenize(chosen_response) if chosen_response else ("", {})
        clean_rejected, _ = pii_proxy.tokenize(rejected_response) if rejected_response else ("", {})

        record_id = f"dpo_{uuid.uuid4().hex[:12]}"
        now = datetime.now(timezone.utc)
        try:
            async with AsyncSessionLocal() as db:
                pair = DPOPreferencePairRecord(
                    id=record_id,
                    task_type=task_type,
                    prompt=clean_prompt,
                    chosen_response=clean_chosen,
                    rejected_response=clean_rejected,
                    user_feedback=user_feedback,
                    metadata_json=json.dumps(metadata or {}),
                    created_at=now
                )
                db.add(pair)
                await db.commit()

            log_debug_telemetry("dpo_pair_logged", {
                "pair_id": record_id,
                "task_type": task_type,
                "feedback": user_feedback
            })
            return record_id
        except Exception as e:
            log_debug_telemetry("dpo_persist_error", {"error": str(e)})
            return ""

    @classmethod
    def record_preference_pair(
        cls,
        task_type: str,
        prompt: str,
        chosen_response: str,
        rejected_response: str,
        user_feedback: Optional[str] = "aligned",
        metadata: Optional[Dict[str, Any]] = None
    ) -> str:
        """Synchronous wrapper executing through isolated synchronous SessionLocal."""
        from core.pii_proxy import pii_proxy
        clean_prompt, _ = pii_proxy.tokenize(prompt) if prompt else ("", {})
        clean_chosen, _ = pii_proxy.tokenize(chosen_response) if chosen_response else ("", {})
        clean_rejected, _ = pii_proxy.tokenize(rejected_response) if rejected_response else ("", {})

        record_id = f"dpo_{uuid.uuid4().hex[:12]}"
        now = datetime.now(timezone.utc)
        try:
            with SessionLocal() as db:
                pair = DPOPreferencePairRecord(
                    id=record_id,
                    task_type=task_type,
                    prompt=clean_prompt,
                    chosen_response=clean_chosen,
                    rejected_response=clean_rejected,
                    user_feedback=user_feedback,
                    metadata_json=json.dumps(metadata or {}),
                    created_at=now
                )
                db.add(pair)
                db.commit()

            log_debug_telemetry("dpo_pair_logged", {
                "pair_id": record_id,
                "task_type": task_type,
                "feedback": user_feedback
            })
            return record_id
        except Exception as e:
            log_debug_telemetry("dpo_persist_error", {"error": str(e)})
            return ""

    @staticmethod
    async def aget_dataset(
        limit: int = 100,
        task_type: Optional[str] = None
    ) -> List[Dict[str, Any]]:
        """Asynchronously fetch preference pairs formatted for DPO training pipeline."""
        try:
            async with AsyncSessionLocal() as db:
                query = select(DPOPreferencePairRecord)
                if task_type:
                    query = query.where(DPOPreferencePairRecord.task_type == task_type)
                query = query.order_by(DPOPreferencePairRecord.created_at.desc()).limit(limit)
                result = await db.execute(query)
                records = result.scalars().all()

                return [
                    {
                        "id": r.id,
                        "task_type": r.task_type,
                        "prompt": r.prompt,
                        "chosen": r.chosen_response,
                        "rejected": r.rejected_response,
                        "feedback": r.user_feedback,
                        "created_at": r.created_at.isoformat() if r.created_at else None
                    }
                    for r in records
                ]
        except Exception as e:
            log_debug_telemetry("dpo_fetch_error", {"error": str(e)})
            return []

    @classmethod
    def get_dataset(
        cls,
        limit: int = 100,
        task_type: Optional[str] = None
    ) -> List[Dict[str, Any]]:
        """Synchronous wrapper fetching dataset through synchronous SessionLocal."""
        try:
            with SessionLocal() as db:
                query = db.query(DPOPreferencePairRecord)
                if task_type:
                    query = query.filter(DPOPreferencePairRecord.task_type == task_type)
                records = query.order_by(DPOPreferencePairRecord.created_at.desc()).limit(limit).all()
                return [
                    {
                        "id": r.id,
                        "task_type": r.task_type,
                        "prompt": r.prompt,
                        "chosen": r.chosen_response,
                        "rejected": r.rejected_response,
                        "feedback": r.user_feedback,
                        "created_at": r.created_at.isoformat() if r.created_at else None
                    }
                    for r in records
                ]
        except Exception as e:
            log_debug_telemetry("dpo_fetch_error", {"error": str(e)})
            return []

    @staticmethod
    async def aget_stats() -> Dict[str, Any]:
        """Asynchronous summary metrics of the preference pair collection."""
        try:
            async with AsyncSessionLocal() as db:
                total = await db.scalar(select(func.count(DPOPreferencePairRecord.id))) or 0
                return {"total_pairs": int(total), "status": "active"}
        except Exception as e:
            logger.warning(f"Error fetching DPO stats: {e}")
            return {"total_pairs": 0, "status": "idle"}

    @classmethod
    def get_stats(cls) -> Dict[str, Any]:
        """Synchronous wrapper fetching stats through synchronous SessionLocal."""
        try:
            with SessionLocal() as db:
                total = db.query(func.count(DPOPreferencePairRecord.id)).scalar() or 0
                return {"total_pairs": int(total), "status": "active"}
        except Exception as e:
            logger.warning(f"Error fetching DPO stats: {e}")
            return {"total_pairs": 0, "status": "idle"}


# Global singleton instance
dpo_flywheel = DPOFlywheelService()
