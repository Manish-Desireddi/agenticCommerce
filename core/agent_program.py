"""
core/agent_program.py

Abstract Agent Program interfaces implementing the 5 AI agent paradigms:
  1. ReactiveAgent      - stateless percept->action mapping
  2. ModelBasedAgent    - percept + internal state -> (action, updated_state)
  3. GoalBasedAgent     - goal + state -> List[action] plan
  4. UtilityBasedAgent  - action_space -> (best_action, utility_score)
  5. LearningAgent      - feedback loop adjusting internal parameters

StrategyManager dynamically selects and executes the correct paradigm based on
computational cost and required reasoning depth for a given task.
"""

from __future__ import annotations

import time
import re
import logging
from abc import ABC, abstractmethod
from collections import OrderedDict
from dataclasses import dataclass, field
from enum import Enum, auto
from threading import Lock
from typing import Any, Dict, List, Optional, Tuple

logger = logging.getLogger(__name__)


# -- Paradigm Discriminator ---------------------------------------------------

class AgentParadigm(Enum):
    REACTIVE       = auto()
    MODEL_BASED    = auto()
    GOAL_BASED     = auto()
    UTILITY_BASED  = auto()
    LEARNING       = auto()
    COGNITIVE_LOOP = auto()


class CognitiveStage(Enum):
    PERCEPTION                = "stage_1_perception"
    INFERENCE                 = "stage_2_inference"
    INTENT_SENTIMENT          = "stage_2_intent_sentiment"
    GROUNDING                 = "stage_3_grounding"
    ECONOMIC_POLICY_GROUNDING = "stage_3_economic_policy_grounding"
    SIMULATION                = "stage_4_simulation"
    MULTI_PATH_SIMULATION     = "stage_4_multi_path_simulation"
    SYNTHESIS                 = "stage_5_synthesis"
    EMPATHETIC_SYNTHESIS      = "stage_5_empathetic_synthesis"
    VERIFICATION              = "stage_6_verification"
    MAKER_CHECKER_PERSISTENCE = "stage_6_maker_checker_persistence"


# -- Shared Percept / Action Types --------------------------------------------

@dataclass
class Percept:
    """Raw sensory input delivered to any agent."""
    payload:    Dict[str, Any]
    source:     str = "system"
    timestamp:  float = field(default_factory=time.perf_counter)


@dataclass
class Action:
    """Discrete action produced by any agent."""
    name:        str
    parameters:  Dict[str, Any] = field(default_factory=dict)
    confidence:  float = 1.0
    paradigm:    AgentParadigm = AgentParadigm.REACTIVE


@dataclass
class AgentProgramResult:
    """Unified result envelope returned by all paradigm agents."""
    paradigm:     AgentParadigm
    action:       Action
    metadata:     Dict[str, Any] = field(default_factory=dict)
    latency_ms:   float = 0.0
    success:      bool = True
    error:        Optional[str] = None


# -- Abstract Base: Reactive --------------------------------------------------

class ReactiveAgent(ABC):
    """
    Simple reflex agent. No internal state. O(1) lookup.
    percept -> action mapping via condition-action rules.
    """

    paradigm: AgentParadigm = AgentParadigm.REACTIVE

    @abstractmethod
    async def perceive(self, percept: Percept) -> Action:
        """Map percept directly to an action without maintaining state."""

    async def run(self, percept: Percept) -> AgentProgramResult:
        t0 = time.perf_counter()
        try:
            action = await self.perceive(percept)
            return AgentProgramResult(
                paradigm=self.paradigm,
                action=action,
                latency_ms=(time.perf_counter() - t0) * 1000.0,
            )
        except Exception as exc:
            return AgentProgramResult(
                paradigm=self.paradigm,
                action=Action(name="noop"),
                latency_ms=(time.perf_counter() - t0) * 1000.0,
                success=False,
                error=str(exc),
            )


# -- Abstract Base: Model-Based -----------------------------------------------

class ModelBasedAgent(ABC):
    """
    Model-based reflex agent. Maintains an explicit world-model / state.
    percept + state -> (action, updated_state).
    State is instance-scoped with bounded OrderedDict (<= 128 keys) to prevent
    concurrency leaks across shoppers.
    """

    paradigm: AgentParadigm = AgentParadigm.MODEL_BASED

    def __init__(self, max_state_keys: int = 128) -> None:
        self._state: OrderedDict[str, Any] = OrderedDict()
        self._max_state_keys: int = max_state_keys

    @abstractmethod
    async def perceive(
        self,
        percept: Percept,
        state: Dict[str, Any],
    ) -> Tuple[Action, Dict[str, Any]]:
        """Produce action and updated world state from percept and current state."""

    async def run(self, percept: Percept) -> AgentProgramResult:
        t0 = time.perf_counter()
        try:
            action, updated_state = await self.perceive(percept, dict(self._state))
            self._state = OrderedDict(updated_state or {})
            while len(self._state) > self._max_state_keys:
                self._state.popitem(last=False)
            return AgentProgramResult(
                paradigm=self.paradigm,
                action=action,
                metadata={"world_state_snapshot": dict(self._state)},
                latency_ms=(time.perf_counter() - t0) * 1000.0,
            )
        except Exception as exc:
            return AgentProgramResult(
                paradigm=self.paradigm,
                action=Action(name="noop"),
                latency_ms=(time.perf_counter() - t0) * 1000.0,
                success=False,
                error=str(exc),
            )

    def get_state(self) -> Dict[str, Any]:
        return dict(self._state)

    def reset_state(self) -> None:
        self._state = OrderedDict()


# -- Abstract Base: Goal-Based ------------------------------------------------

class GoalBasedAgent(ABC):
    """
    Goal-based agent. Searches for action sequences that satisfy a declared goal.
    Typical implementation: A* / BFS / iterative deepening over state space.
    plan(goal, initial_state) -> List[Action]
    """

    paradigm: AgentParadigm = AgentParadigm.GOAL_BASED

    @abstractmethod
    async def plan(
        self,
        goal: Dict[str, Any],
        initial_state: Dict[str, Any],
    ) -> List[Action]:
        """Generate an ordered action sequence that reaches the goal state."""

    async def run(
        self,
        goal: Dict[str, Any],
        initial_state: Dict[str, Any],
    ) -> AgentProgramResult:
        t0 = time.perf_counter()
        try:
            actions = await self.plan(goal, initial_state)
            first = actions[0] if actions else Action(name="noop")
            return AgentProgramResult(
                paradigm=self.paradigm,
                action=first,
                metadata={"full_plan": [a.__dict__ for a in actions], "plan_depth": len(actions)},
                latency_ms=(time.perf_counter() - t0) * 1000.0,
            )
        except Exception as exc:
            return AgentProgramResult(
                paradigm=self.paradigm,
                action=Action(name="noop"),
                latency_ms=(time.perf_counter() - t0) * 1000.0,
                success=False,
                error=str(exc),
            )


# -- Abstract Base: Utility-Based ---------------------------------------------

class UtilityBasedAgent(ABC):
    """
    Utility-based agent. Assigns a scalar utility score to each candidate action
    and selects the action maximising expected utility.
    evaluate(action_space) -> (best_action, utility_score)
    """

    paradigm: AgentParadigm = AgentParadigm.UTILITY_BASED

    @abstractmethod
    async def evaluate(
        self,
        action_space: List[Dict[str, Any]],
        context: Dict[str, Any],
    ) -> Tuple[Action, float]:
        """Score each candidate action and return the highest-utility one."""

    async def run(
        self,
        action_space: List[Dict[str, Any]],
        context: Dict[str, Any],
    ) -> AgentProgramResult:
        t0 = time.perf_counter()
        try:
            best_action, utility = await self.evaluate(action_space, context)
            return AgentProgramResult(
                paradigm=self.paradigm,
                action=best_action,
                metadata={"utility_score": utility, "candidates_evaluated": len(action_space)},
                latency_ms=(time.perf_counter() - t0) * 1000.0,
            )
        except Exception as exc:
            return AgentProgramResult(
                paradigm=self.paradigm,
                action=Action(name="noop"),
                latency_ms=(time.perf_counter() - t0) * 1000.0,
                success=False,
                error=str(exc),
            )


# -- Abstract Base: Learning --------------------------------------------------

class LearningAgent(ABC):
    """
    Learning agent. Closed-loop feedback mechanism that continuously adjusts
    internal parameters (thresholds, weights) based on observed outcomes.

    Components (Russell & Norvig):
      - Performance element: selects actions
      - Critic:              evaluates outcomes against a performance standard
      - Learning element:    updates the performance element
      - Problem generator:   explores sub-optimal actions to gather new data
    """

    paradigm: AgentParadigm = AgentParadigm.LEARNING

    @abstractmethod
    async def observe(self, feedback: Dict[str, Any]) -> None:
        """Ingest feedback from the environment (success / fail signals)."""

    @abstractmethod
    async def adapt(self) -> Dict[str, Any]:
        """Update internal parameters from accumulated feedback. Returns diff."""

    @abstractmethod
    def get_parameters(self) -> Dict[str, Any]:
        """Return current learned parameter set."""

    async def run(self, feedback: Dict[str, Any]) -> AgentProgramResult:
        t0 = time.perf_counter()
        try:
            await self.observe(feedback)
            diff = await self.adapt()
            return AgentProgramResult(
                paradigm=self.paradigm,
                action=Action(name="parameter_update", parameters=diff),
                metadata={"updated_parameters": self.get_parameters()},
                latency_ms=(time.perf_counter() - t0) * 1000.0,
            )
        except Exception as exc:
            return AgentProgramResult(
                paradigm=self.paradigm,
                action=Action(name="noop"),
                latency_ms=(time.perf_counter() - t0) * 1000.0,
                success=False,
                error=str(exc),
            )


# -- Abstract Base: Cognitive Loop --------------------------------------------

class CognitiveLoopAgent(ABC):
    """
    Unified Six-Stage Cognitive Loop executing:
      Stage 1: Multi-Signal Perception (hydrating 3-tier working, episodic, and semantic memory)
      Stage 2: Intent, Urgency & Sentiment Inference (situational register, buyer context)
      Stage 3: Dynamic Economic & Policy Grounding (typed MCP ToolSpecs for inventory, COGS, floors, CRAG policies)
      Stage 4: Multi-Path Outcome Simulation (evaluating trajectories against margin, clearance, LTV retention)
      Stage 5: Empathetic & Actionable Synthesis (context-aware natural language + structured multi-option cards)
      Stage 6: Maker-Checker Verification & State Persistence (solvency verification, HMAC leasing, PostgreSQL commit)
    """

    @property
    def paradigm(self) -> AgentParadigm:
        return AgentParadigm.COGNITIVE_LOOP

    @abstractmethod
    async def stage_1_perceive(self, percept: Percept, user_id: str = "default_user", session_id: Optional[str] = None) -> Dict[str, Any]:
        """Stage 1: Multi-Signal Perception (hydrating 3-tier memory)."""
        ...

    @abstractmethod
    async def stage_2_infer(self, perception: Dict[str, Any]) -> Dict[str, Any]:
        """Stage 2: Intent, Urgency & Sentiment Inference."""
        ...

    @abstractmethod
    async def stage_3_ground(self, inference: Dict[str, Any]) -> Dict[str, Any]:
        """Stage 3: Dynamic Economic & Policy Grounding via typed MCP ToolSpecs."""
        ...

    @abstractmethod
    async def stage_4_simulate(self, grounding: Dict[str, Any]) -> List[Dict[str, Any]]:
        """Stage 4: Multi-Path Outcome Simulation (margin vs clearance vs LTV)."""
        ...

    @abstractmethod
    async def stage_5_synthesize(self, simulations: List[Dict[str, Any]], context: Dict[str, Any]) -> Dict[str, Any]:
        """Stage 5: Empathetic & Actionable Synthesis (multi-option cards)."""
        ...

    @abstractmethod
    async def stage_6_verify_and_persist(self, synthesis: Dict[str, Any], context: Dict[str, Any]) -> AgentProgramResult:
        """Stage 6: Maker-Checker Verification & State Persistence."""
        ...

    async def execute_loop(
        self,
        percept: Percept,
        user_id: str = "default_user",
        session_id: Optional[str] = None
    ) -> AgentProgramResult:
        t0 = time.perf_counter()
        try:
            p_data = await self.stage_1_perceive(percept, user_id, session_id)
            i_data = await self.stage_2_infer(p_data)
            g_data = await self.stage_3_ground(i_data)
            s_data = await self.stage_4_simulate(g_data)
            syn_data = await self.stage_5_synthesize(s_data, context={**p_data, **i_data, **g_data})
            res = await self.stage_6_verify_and_persist(syn_data, context={**p_data, **i_data, **g_data})
            res.latency_ms = (time.perf_counter() - t0) * 1000.0
            return res
        except Exception as exc:
            logger.error(f"Cognitive loop execution failed: {exc}", exc_info=True)
            return AgentProgramResult(
                paradigm=self.paradigm,
                action=Action(name="cognitive_error_fallback", parameters={"error": str(exc)}),
                latency_ms=(time.perf_counter() - t0) * 1000.0,
                success=False,
                error=str(exc)
            )


# -- Strategy Manager ---------------------------------------------------------

@dataclass
class _StrategyEntry:
    paradigm:           AgentParadigm
    instance:           Any
    computational_cost: int = 1
    reasoning_depth:    int = 1


# Paradigm semantic intent descriptors for semantic classification
PARADIGM_SEMANTIC_INTENTS: Dict[AgentParadigm, str] = {
    AgentParadigm.COGNITIVE_LOOP: (
        "negotiate price discount volume bulk deal concessions startup tranche settlement "
        "defective return refund warranty replacement spoiled dairy milk delivered broken damaged claim grace waiver "
        "bundle workstation podcasting desk setup multi-item compatibility constraint solver"
    ),
    AgentParadigm.REACTIVE: (
        "instant direct checkout payment transaction charge buy now authorization gating"
    ),
    AgentParadigm.LEARNING: (
        "user feedback alignment reward rating correction evaluation preference critique"
    ),
    AgentParadigm.GOAL_BASED: (
        "multi-step plan sequence milestones checklist goal roadmap workflow"
    ),
    AgentParadigm.UTILITY_BASED: (
        "compare options trade-off ranking utility scoring candidate evaluation alternatives"
    ),
    AgentParadigm.MODEL_BASED: (
        "conversational shopping assistant search products find clothes shoes electronics browse"
    )
}

_PROTOTYPE_VECTORS: Dict[AgentParadigm, List[float]] = {}
_PROTOTYPE_LOCK = Lock() if "Lock" in globals() else None


class StrategyManager:
    """
    Central registry and router for paradigm agents with Semantic Intent Classification.
    Uses semantic vector embeddings and cosine similarity to dynamically select the optimal
    paradigm agent, eliminating brittle keyword heuristics.
    """

    def __init__(self) -> None:
        self._registry: Dict[AgentParadigm, _StrategyEntry] = {}
        self._intent_cache: Dict[str, AgentParadigm] = {}

    def register(
        self,
        paradigm: AgentParadigm,
        instance: Any,
        computational_cost: int = 1,
        reasoning_depth: int = 1,
    ) -> None:
        self._registry[paradigm] = _StrategyEntry(
            paradigm=paradigm,
            instance=instance,
            computational_cost=computational_cost,
            reasoning_depth=reasoning_depth,
        )
        logger.debug(
            "StrategyManager registered paradigm=%s cost=%d depth=%d",
            paradigm.name, computational_cost, reasoning_depth,
        )

    def _get_semantic_match(self, text_input: str) -> Optional[AgentParadigm]:
        """Calculates semantic similarity between query and paradigm intent prototypes."""
        if not text_input or len(text_input.strip()) < 3:
            return None

        clean_text = text_input.strip().lower()
        if clean_text in self._intent_cache:
            return self._intent_cache[clean_text]

        # Fast semantic token scoring with stopword removal
        STOPWORDS = {"my", "i", "a", "an", "the", "in", "on", "was", "is", "for", "to", "of", "and", "it", "with", "can", "you", "me", "need"}
        scores: Dict[AgentParadigm, float] = {}
        query_words = set(re.findall(r"\w+", clean_text))
        content_words = query_words - STOPWORDS
        if not content_words:
            content_words = query_words

        for p, proto_str in PARADIGM_SEMANTIC_INTENTS.items():
            proto_words = set(re.findall(r"\w+", proto_str.lower()))
            overlap = len(content_words & proto_words)
            if overlap > 0:
                scores[p] = overlap / max(1, len(content_words))

        # Try dense vector embeddings if available
        try:
            from retrieval.embeddings import embedding_engine
            global _PROTOTYPE_VECTORS
            if not _PROTOTYPE_VECTORS:
                for p, proto_str in PARADIGM_SEMANTIC_INTENTS.items():
                    vec = embedding_engine.encode([proto_str])[0]
                    norm = sum(x * x for x in vec) ** 0.5
                    _PROTOTYPE_VECTORS[p] = [x / max(1e-6, norm) for x in vec]

            q_vec = embedding_engine.encode([clean_text])[0]
            q_norm = sum(x * x for x in q_vec) ** 0.5
            q_unit = [x / max(1e-6, q_norm) for x in q_vec]

            for p, p_vec in _PROTOTYPE_VECTORS.items():
                cos_sim = sum(a * b for a, b in zip(q_unit, p_vec))
                scores[p] = max(scores.get(p, 0.0), cos_sim)
        except Exception:
            pass

        if scores:
            best_paradigm = max(scores.items(), key=lambda x: x[1])
            if best_paradigm[1] >= 0.28:
                if len(self._intent_cache) < 256:
                    self._intent_cache[clean_text] = best_paradigm[0]
                return best_paradigm[0]

        return None

    def select_paradigm(self, task_context: Any) -> AgentParadigm:
        """Semantic & contextual paradigm selection."""
        if isinstance(task_context, str):
            task_context = {
                "instruction": task_context,
                "query": task_context,
            }
        elif not isinstance(task_context, dict):
            task_context = {}

        forced = task_context.get("force_paradigm")
        if forced and isinstance(forced, AgentParadigm):
            return forced

        action = str(task_context.get("action", "")).lower()
        amount_val = float(task_context.get("amount_inr") or 0.0)
        is_explicit_checkout = action == "checkout" and amount_val > 0.0

        is_multi_turn  = bool(task_context.get("session_id")) or bool(task_context.get("history"))
        has_goal       = bool(task_context.get("goal"))
        has_candidates = bool(task_context.get("action_space"))
        is_feedback    = bool(task_context.get("feedback"))

        # Explicit action routes
        if action in ("negotiate", "resolution_claim", "bundle_setup") or bool(task_context.get("cognitive_loop")):
            if not self._registry or AgentParadigm.COGNITIVE_LOOP in self._registry:
                return AgentParadigm.COGNITIVE_LOOP

        if is_feedback and AgentParadigm.LEARNING in self._registry:
            return AgentParadigm.LEARNING

        if is_explicit_checkout and AgentParadigm.REACTIVE in self._registry:
            return AgentParadigm.REACTIVE

        # Semantic classification based on text content
        query_text = str(task_context.get("instruction") or task_context.get("query") or "")
        if query_text:
            semantic_match = self._get_semantic_match(query_text)
            if semantic_match and semantic_match in self._registry:
                return semantic_match
            if semantic_match == AgentParadigm.COGNITIVE_LOOP and (not self._registry or AgentParadigm.COGNITIVE_LOOP in self._registry):
                return AgentParadigm.COGNITIVE_LOOP

        if is_multi_turn and AgentParadigm.MODEL_BASED in self._registry:
            return AgentParadigm.MODEL_BASED
        if has_goal and AgentParadigm.GOAL_BASED in self._registry:
            return AgentParadigm.GOAL_BASED
        if has_candidates and AgentParadigm.UTILITY_BASED in self._registry:
            return AgentParadigm.UTILITY_BASED

        if AgentParadigm.MODEL_BASED in self._registry:
            return AgentParadigm.MODEL_BASED
        if AgentParadigm.GOAL_BASED in self._registry:
            return AgentParadigm.GOAL_BASED

        return AgentParadigm.MODEL_BASED

    def get_agent(self, paradigm: AgentParadigm) -> Optional[Any]:
        entry = self._registry.get(paradigm)
        return entry.instance if entry else None

    def registered_paradigms(self) -> List[AgentParadigm]:
        return list(self._registry.keys())


# Module-level singleton populated by concrete agents on import
strategy_manager = StrategyManager()
