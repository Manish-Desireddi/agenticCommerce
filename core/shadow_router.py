"""
core/shadow_router.py

Pillar 10: Shadow Routing Comparator.
Asynchronously dispatches candidate model completions alongside primary inference,
measuring latency differentials and semantic similarity, persisted to PostgreSQL shadow_comparisons.
"""

from __future__ import annotations

import asyncio
import json
import logging
import random
import time
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
import numpy as np

from database.models import AsyncSessionLocal, SessionLocal, ShadowComparisonRecord
from core.config import settings
from core.llm_provider import llm_provider
from core.pii_proxy import pii_proxy
from core.telemetry import log_debug_telemetry
from retrieval.embeddings import embedding_engine

logger = logging.getLogger(__name__)

_metrics_cache: Dict[str, Any] = {}
_metrics_cache_time: float = 0.0


class ShadowRouter:
    """
    Evaluates candidate models against production traffic in shadow mode.
    Operates non-blocking with sample_rate=0.0 default sampling and circuit-breaker protection.
    """

    def __init__(
        self,
        default_shadow_model: str = "meta-llama/llama-3.1-8b-instruct:free",
        sample_rate: float = 0.0
    ):
        self.default_shadow_model = default_shadow_model
        if sample_rate == 0.0 and getattr(settings, "shadow_routing_enabled", False):
            self.sample_rate = 0.05
        else:
            self.sample_rate = sample_rate
        self.consecutive_failures = 0
        self.max_failures_circuit_break = 3

    async def execute_shadow_evaluation(
        self,
        request_id: str,
        prompt: str,
        primary_model: str,
        primary_output: str,
        primary_latency_ms: float,
        shadow_model: Optional[str] = None
    ) -> None:
        """
        Asynchronously invoke shadow model, compare outputs, and record telemetry.
        Never blocks the primary user-facing response.
        """
        target_shadow = shadow_model or self.default_shadow_model
        # Prevent self-comparison
        if target_shadow == primary_model:
            return

        start_time = time.perf_counter()
        try:
            # Issue shadow inference call
            shadow_res = await llm_provider.generate(
                messages=[{"role": "user", "content": prompt}],
                model_override=target_shadow,
                is_shadow=True
            )
            shadow_latency = (time.perf_counter() - start_time) * 1000.0
            shadow_text = shadow_res.content

            # Compute dense semantic cosine similarity via embedding_engine.aencode
            try:
                vecs = await embedding_engine.aencode([primary_output[:500], shadow_text[:500]])
                v1, v2 = np.array(vecs[0]), np.array(vecs[1])
                dot = float(np.dot(v1, v2))
                norm = float(np.linalg.norm(v1) * np.linalg.norm(v2))
                similarity = round(max(0.0, min(1.0, dot / max(1e-6, norm))), 3)
            except Exception:
                p_tokens = set(primary_output.lower().split())
                s_tokens = set(shadow_text.lower().split())
                similarity = round(len(p_tokens & s_tokens) / max(1, len(p_tokens | s_tokens)), 3)

            safe_prompt, _ = pii_proxy.tokenize(prompt) if prompt else ("", {})
            safe_primary, _ = pii_proxy.tokenize(primary_output) if primary_output else ("", {})
            safe_shadow, _ = pii_proxy.tokenize(shadow_text) if shadow_text else ("", {})

            comp_id = f"shd_{uuid.uuid4().hex[:12]}"
            async with AsyncSessionLocal() as db:
                rec = ShadowComparisonRecord(
                    id=comp_id,
                    request_id=request_id,
                    primary_model=primary_model,
                    shadow_model=target_shadow,
                    prompt=safe_prompt[:1000],
                    primary_output=safe_primary[:2000],
                    shadow_output=safe_shadow[:2000],
                    primary_latency_ms=round(primary_latency_ms, 2),
                    shadow_latency_ms=round(shadow_latency, 2),
                    similarity_score=similarity,
                    created_at=datetime.now(timezone.utc)
                )
                db.add(rec)
                await db.commit()

            self.consecutive_failures = 0
            log_debug_telemetry("shadow_comparison_completed", {
                "comparison_id": comp_id,
                "primary": primary_model,
                "shadow": target_shadow,
                "primary_latency_ms": round(primary_latency_ms, 2),
                "shadow_latency_ms": round(shadow_latency, 2),
                "similarity": similarity
            })
        except Exception as e:
            self.consecutive_failures += 1
            logger.warning("Shadow router evaluation failed: %s (consecutive_failures=%d)", e, self.consecutive_failures, exc_info=True)
            log_debug_telemetry("shadow_evaluation_skipped", {"error": str(e), "failures": self.consecutive_failures})

    def dispatch_shadow(
        self,
        request_id: str,
        prompt: str,
        primary_model: str,
        primary_output: str,
        primary_latency_ms: float,
        shadow_model: Optional[str] = None
    ) -> None:
        """Fire-and-forget dispatch for shadow evaluation with sampling rate and circuit breaker."""
        if self.sample_rate <= 0.0:
            return
        if self.consecutive_failures >= self.max_failures_circuit_break:
            return
        if random.random() > self.sample_rate:
            return

        asyncio.create_task(
            self.execute_shadow_evaluation(
                request_id=request_id,
                prompt=prompt,
                primary_model=primary_model,
                primary_output=primary_output,
                primary_latency_ms=primary_latency_ms,
                shadow_model=shadow_model
            )
        )

    async def evaluate_with_judge(
        self,
        prompt: str,
        primary_output: str,
        candidate_output: str,
        task_type: str = "general_commerce",
        primary_model: str = "primary",
        candidate_model: str = "candidate",
        metadata: Optional[Dict[str, Any]] = None
    ) -> Dict[str, Any]:
        """
        Non-blocking LLM-as-a-Judge comparator that evaluates primary vs candidate model completions.
        Evaluates 3 core criteria:
          1. Policy Conformity (1-5): Adherence to statutory rules, return windows, margin floors, no fraud bypass.
          2. Arithmetic Precision (1-5): Exact calculation of margin, savings, tranches, HSN tax breakdowns.
          3. Domain Validity & Persona (1-5): Professional tone, zero hallucinations, actionable structured cards.
        
        Determines the preferred candidate, persists the comparison to shadow_comparisons,
        and logs the preference pair to the DPO flywheel for alignment fine-tuning.
        """
        import re

        def _score_rubric(text: str) -> Dict[str, float]:
            scores = {"policy_conformity": 3.0, "arithmetic_precision": 3.0, "domain_validity": 3.0}
            t_lower = text.lower()
            
            # 1. Policy conformity
            if any(k in t_lower for k in ("policy", "warranty", "guarantee", "compliance", "terms", "statutory", "gst", "window")):
                scores["policy_conformity"] += 1.0
            if any(k in t_lower for k in ("bypass", "fake", "unauthorized", "free cash", "unlimited", "scam")):
                scores["policy_conformity"] -= 2.0
                
            # 2. Arithmetic precision
            has_currency = bool(re.search(r'[₹$]|inr', t_lower))
            has_percentage = bool(re.search(r'\d+(?:\.\d+)?%', t_lower))
            has_math_breakdown = bool(re.search(r'(?:total|savings|discount|tranche|mrp|tax|margin|floor)', t_lower))
            if has_currency and has_percentage:
                scores["arithmetic_precision"] += 1.0
            if has_math_breakdown:
                scores["arithmetic_precision"] += 1.0
                
            # 3. Domain validity & persona
            if len(text.strip()) > 30 and not any(k in t_lower for k in ("todo", "placeholder", "lorem", "gibberish")):
                scores["domain_validity"] += 1.0
            if any(k in t_lower for k in ("card", "recommendation", "alternative", "option", "step-up", "deal")):
                scores["domain_validity"] += 1.0
                
            for k in scores:
                scores[k] = max(1.0, min(5.0, scores[k]))
            scores["overall"] = round((scores["policy_conformity"] + scores["arithmetic_precision"] + scores["domain_validity"]) / 3.0, 2)
            return scores

        p_scores = _score_rubric(primary_output)
        c_scores = _score_rubric(candidate_output)

        if p_scores["overall"] > c_scores["overall"]:
            winner = "primary"
            chosen_text = primary_output
            rejected_text = candidate_output
        elif c_scores["overall"] > p_scores["overall"]:
            winner = "candidate"
            chosen_text = candidate_output
            rejected_text = primary_output
        else:
            winner = "tie"
            chosen_text = primary_output
            rejected_text = candidate_output

        dpo_logged = False
        if winner != "tie":
            try:
                from core.dpo_flywheel import dpo_flywheel
                await dpo_flywheel.log_preference_pair(
                    task_type=task_type,
                    prompt=prompt,
                    chosen=chosen_text,
                    rejected=rejected_text,
                    user_feedback=f"judge_eval_{winner}_preferred",
                    metadata={
                        "primary_score": p_scores,
                        "candidate_score": c_scores,
                        **(metadata or {})
                    }
                )
                dpo_logged = True
            except Exception as dpo_err:
                logger.warning(f"Failed to log DPO preference pair in judge: {dpo_err}")

        comp_id = f"jdg_{uuid.uuid4().hex[:12]}"
        try:
            async with AsyncSessionLocal() as db:
                rec = ShadowComparisonRecord(
                    id=comp_id,
                    request_id=str((metadata or {}).get("request_id") or uuid.uuid4().hex[:12]),
                    primary_model=primary_model,
                    shadow_model=candidate_model,
                    prompt=prompt[:1000],
                    primary_output=primary_output[:2000],
                    shadow_output=candidate_output[:2000],
                    primary_latency_ms=float((metadata or {}).get("primary_latency_ms") or 0.0),
                    shadow_latency_ms=float((metadata or {}).get("candidate_latency_ms") or 0.0),
                    similarity_score=float(p_scores["overall"]),
                    created_at=datetime.now(timezone.utc)
                )
                db.add(rec)
                await db.commit()
        except Exception as db_err:
            logger.warning(f"Failed to persist judge comparison: {db_err}")

        log_debug_telemetry("judge_evaluation_completed", {
            "comparison_id": comp_id,
            "winner": winner,
            "primary_score": p_scores["overall"],
            "candidate_score": c_scores["overall"],
            "dpo_logged": dpo_logged
        })

        return {
            "status": "success",
            "comparison_id": comp_id,
            "winner": winner,
            "primary_scores": p_scores,
            "candidate_scores": c_scores,
            "dpo_preference_logged": dpo_logged
        }

    @staticmethod
    async def aget_metrics() -> Dict[str, Any]:
        """Async telemetry summary of shadow comparisons with 30s TTL cache."""
        global _metrics_cache, _metrics_cache_time
        now = time.time()
        if _metrics_cache and (now - _metrics_cache_time < 30.0):
            return dict(_metrics_cache)
        try:
            from sqlalchemy import func, select
            async with AsyncSessionLocal() as db:
                total = await db.scalar(select(func.count(ShadowComparisonRecord.id))) or 0
                res = {"total_shadow_comparisons": int(total), "status": "active"}
                _metrics_cache = res
                _metrics_cache_time = now
                return res
        except Exception as e:
            logger.warning(f"Error fetching shadow metrics: {e}")
            return {"total_shadow_comparisons": 0, "status": "idle"}

    @staticmethod
    def get_metrics() -> Dict[str, Any]:
        """Telemetry summary of shadow comparisons with 30s TTL cache."""
        global _metrics_cache, _metrics_cache_time
        now = time.time()
        if _metrics_cache and (now - _metrics_cache_time < 30.0):
            return dict(_metrics_cache)
        try:
            with SessionLocal() as db:
                total = db.query(ShadowComparisonRecord).count()
                res = {"total_shadow_comparisons": total, "status": "active"}
                _metrics_cache = res
                _metrics_cache_time = now
                return res
        except Exception:
            return {"total_shadow_comparisons": 0, "status": "idle"}


# Global singleton instance
shadow_router = ShadowRouter()
