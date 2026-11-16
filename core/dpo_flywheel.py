"""
core/dpo_flywheel.py

Pillar 11 & Autonomous Multi-Agent Cognitive Loop:
Direct Preference Optimization (DPO) Flywheel and Preference-Pair Logger.

Provides unified interface to services.dpo_flywheel for both sync and async callers.
"""

from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional

from services.dpo_flywheel import dpo_flywheel as _service_flywheel, DPOFlywheelService

logger = logging.getLogger(__name__)


class DPOFlywheel:
    """
    Non-blocking logger and curator for Direct Preference Optimization (DPO) pairs.
    """

    def __init__(self, service: Optional[DPOFlywheelService] = None) -> None:
        self.service = service or _service_flywheel

    async def log_preference_pair(
        self,
        task_type: str,
        prompt: str,
        chosen: str,
        rejected: str,
        user_feedback: Optional[str] = "aligned",
        metadata: Optional[Dict[str, Any]] = None
    ) -> str:
        return await self.service.arecord_preference_pair(
            task_type=task_type,
            prompt=prompt,
            chosen_response=chosen,
            rejected_response=rejected,
            user_feedback=user_feedback,
            metadata=metadata
        )

    def record_preference_pair_sync(
        self,
        task_type: str,
        prompt: str,
        chosen: str,
        rejected: str,
        user_feedback: Optional[str] = "aligned",
        metadata: Optional[Dict[str, Any]] = None
    ) -> str:
        return self.service.record_preference_pair(
            task_type=task_type,
            prompt=prompt,
            chosen_response=chosen,
            rejected_response=rejected,
            user_feedback=user_feedback,
            metadata=metadata
        )

    async def get_preference_pairs(
        self,
        task_type: Optional[str] = None,
        limit: int = 50
    ) -> List[Dict[str, Any]]:
        return await self.service.aget_preference_pairs(task_type=task_type, limit=limit)


# Global singleton instance
dpo_flywheel = DPOFlywheel()
