"""
core/llm_provider.py

Unified async LLM provider abstraction backed by OpenRouter Cloud REST API via httpx.
Supports OpenRouter Cloud models (primary), dynamic model switching, fallback chains,
and circuit breaking.
"""

from __future__ import annotations
from tenacity import retry, stop_after_attempt, wait_exponential, retry_if_exception_type, retry_if_exception, RetryError

def is_retryable_llm_error(exc: BaseException) -> bool:
    # tenacity catches BaseException; retrying a CancelledError swallowed asyncio.wait_for timeouts, so a
    # caller's time budget (e.g. the negotiator's) was ignored until the retried call finished.
    if not isinstance(exc, Exception):
        return False
    if isinstance(exc, (ValueError, KeyError)):
        return False
    # A 429 on the shared free tier is certain to fail again until the cooldown ends; replaying it only burns quota.
    if type(exc).__name__ == "FreeModelRateLimited":
        return False
    err_str = str(exc)
    if (
        '401' in err_str
        or 'User not found' in err_str
        or 'AuthenticationError' in type(exc).__name__
        or 'circuit breaker' in err_str.lower()
        or 'all models exhausted' in err_str.lower()
        or 'none' in err_str.lower()
    ):
        return False
    return True


import asyncio
import json
import logging
import os
import re
import time
import urllib.error
import urllib.request
from enum import Enum
from typing import Any, Dict, List, Optional

import httpx
from pydantic import BaseModel, Field

from core.config import settings, normalize_openrouter_model_id
from core.telemetry import ExecutionTimer, log_debug_telemetry

logger = logging.getLogger(__name__)

from core.free_models import is_free_model_id

# Without a visitor pick, at most this many extra free models are tried after the primary one.
MAX_FREE_FALLBACKS = 2


class DecodingProfile(str, Enum):
    GREEDY_DETERMINISTIC = "greedy_deterministic"   # temp=0.0, top_p=1.0 for catalog & policy RAG
    NUCLEUS_EMPATHY      = "nucleus_empathy"        # temp=0.35, top_p=0.90 for natural language empathy
    SPECULATIVE_CASCADE  = "speculative_cascade"    # 8B draft -> frontier verifier cascade


class LLMProviderConfig(BaseModel):
    """Descriptor for a registered LLM model."""

    provider_id: str = Field(description="LiteLLM/OpenRouter model string, e.g. 'openrouter/meta-llama/llama-3.1-70b-instruct'")
    display_name: str = Field(description="Human-readable name for UI display")
    context_window: int = Field(default=131072)
    supports_tool_calling: bool = Field(default=True)
    supports_structured_output: bool = Field(default=True)
    category: str = Field(default="cloud", description="cloud | local")
    base_url: Optional[str] = Field(default=None)
    api_key: Optional[str] = Field(default=None)
    max_tokens: Optional[int] = Field(default=None)
    cost_per_1k_tokens: Optional[float] = Field(default=None)


class LLMResponse(BaseModel):
    """Standardized response from any LLM call."""

    content: str
    model_profile: str
    latency_ms: float
    token_usage: Dict[str, int] = Field(default_factory=dict)
    finish_reason: str = "stop"


def parse_llm_json(raw_text: str) -> Dict[str, Any]:
    """
    Robustly parses JSON from LLM generation output, resilient against:
    - Markdown code fences (```json ... ``` or ``` ... ```)
    - Preamble conversational text
    - Trailing commentary
    - Leading/trailing whitespace
    """
    if not raw_text or not str(raw_text).strip():
        return {}

    text = str(raw_text).strip()

    # 1. Strip <think>...</think> reasoning blocks from DeepSeek / reasoning models
    text = re.sub(r"<think>[\s\S]*?</think>", "", text, flags=re.IGNORECASE).strip()

    # 2. Direct parse attempt
    try:
        res = json.loads(text)
        if isinstance(res, dict):
            return res
        elif isinstance(res, list):
            return {"items": res}
    except Exception:
        pass

    # 3. Strip markdown code blocks
    fence_pattern = r"```(?:json)?\s*([\s\S]*?)\s*```"
    fence_match = re.search(fence_pattern, text, re.IGNORECASE)
    if fence_match:
        extracted = fence_match.group(1).strip()
        extracted = re.sub(r"<think>[\s\S]*?</think>", "", extracted, flags=re.IGNORECASE).strip()
        try:
            res = json.loads(extracted)
            if isinstance(res, dict):
                return res
            elif isinstance(res, list):
                return {"items": res}
        except Exception:
            pass

    # 4. Extract first valid JSON object or array using bracket balancing regex
    obj_match = re.search(r"(\{[\s\S]*\}|\[[\s\S]*\])", text)
    if obj_match:
        extracted = obj_match.group(0).strip()
        try:
            res = json.loads(extracted)
            if isinstance(res, dict):
                return res
            elif isinstance(res, list):
                return {"items": res}
        except Exception:
            pass

    log_debug_telemetry("parse_llm_json_warning", {"raw_sample": text[:150]})
    return {}


def _parse_param_size(size_str: str) -> float:
    match = re.search(r"([\d\.]+)", str(size_str))
    if match:
        return float(match.group(1))
    return 0.0


VERIFIED_FREE_TOOL_MODELS: List[LLMProviderConfig] = [
    LLMProviderConfig(
        provider_id="openrouter/free",
        display_name="OpenRouter Free Auto-Router",
        context_window=131072,
        supports_tool_calling=True,
        supports_structured_output=True,
        category="cloud",
        cost_per_1k_tokens=0.0
    ),
    LLMProviderConfig(
        provider_id="openrouter/meta-llama/llama-3.3-70b-instruct:free",
        display_name="Llama 3.3 70B Instruct (Free)",
        context_window=131072,
        supports_tool_calling=True,
        supports_structured_output=True,
        category="cloud",
        cost_per_1k_tokens=0.0
    ),
    LLMProviderConfig(
        provider_id="openrouter/mistralai/mistral-small-3.2-24b-instruct:free",
        display_name="Mistral Small 24B Instruct (Free)",
        context_window=32768,
        supports_tool_calling=True,
        supports_structured_output=True,
        category="cloud",
        cost_per_1k_tokens=0.0
    ),
    LLMProviderConfig(
        provider_id="openrouter/google/gemini-2.0-flash-exp:free",
        display_name="Gemini 2.0 Flash Exp (Free)",
        context_window=1048576,
        supports_tool_calling=True,
        supports_structured_output=True,
        category="cloud",
        cost_per_1k_tokens=0.0
    ),
    LLMProviderConfig(
        provider_id="openrouter/qwen/qwen-2.5-72b-instruct:free",
        display_name="Qwen 2.5 72B Instruct (Free)",
        context_window=32768,
        supports_tool_calling=True,
        supports_structured_output=True,
        category="cloud",
        cost_per_1k_tokens=0.0
    ),
]

_DYNAMIC_DISCOVERY_CACHE: List[LLMProviderConfig] = []
_DYNAMIC_DISCOVERY_TIMESTAMP: float = 0.0
_DISCOVERY_TTL_SECONDS: float = 300.0


def discover_openrouter_free_tool_models(force_refresh: bool = False) -> List[LLMProviderConfig]:
    """
    Dynamically discover 100% free tool-calling models from OpenRouter.
    Filters models where float(pricing.prompt) == 0 and float(pricing.completion) == 0,
    and supported_parameters includes 'tools' or 'tool_choice'.
    Ranks by context window descending with in-memory TTL caching.
    """
    global _DYNAMIC_DISCOVERY_CACHE, _DYNAMIC_DISCOVERY_TIMESTAMP
    now = time.time()
    if not force_refresh and _DYNAMIC_DISCOVERY_CACHE and (now - _DYNAMIC_DISCOVERY_TIMESTAMP < _DISCOVERY_TTL_SECONDS):
        return _DYNAMIC_DISCOVERY_CACHE

    discovered: List[LLMProviderConfig] = []
    try:
        import urllib.request
        import json

        headers = {"User-Agent": "AgenticCommerce/1.0"}
        if settings.openrouter_api_key:
            headers["Authorization"] = f"Bearer {settings.openrouter_api_key}"

        req = urllib.request.Request(f"{settings.openrouter_base_url}/models", headers=headers)
        with urllib.request.urlopen(req, timeout=8.0) as resp:
            data = json.loads(resp.read().decode())
            raw_models = data.get("data", [])

            for m in raw_models:
                mid = m.get("id", "")
                pricing = m.get("pricing", {})
                p_prompt = float(pricing.get("prompt") or 0.0)
                p_compl = float(pricing.get("completion") or 0.0)
                is_free = (p_prompt == 0.0 and p_compl == 0.0) or mid.endswith(":free")

                supported_params = m.get("supported_parameters", []) or []
                has_tools = "tools" in supported_params or "tool_choice" in supported_params

                if is_free and has_tools:
                    ctx_len = int(m.get("context_length") or 32768)
                    discovered.append(
                        LLMProviderConfig(
                            provider_id=f"openrouter/{mid}" if not mid.startswith("openrouter/") else mid,
                            display_name=f"{m.get('name', mid)} (Free)",
                            context_window=ctx_len,
                            supports_tool_calling=True,
                            supports_structured_output=True,
                            category="cloud",
                            base_url=settings.openrouter_base_url,
                            api_key=settings.openrouter_api_key,
                            max_tokens=min(ctx_len, 4096),
                            cost_per_1k_tokens=0.0
                        )
                    )

            discovered.sort(key=lambda x: x.context_window, reverse=True)

            if discovered:
                _DYNAMIC_DISCOVERY_CACHE = discovered
                _DYNAMIC_DISCOVERY_TIMESTAMP = now
                log_debug_telemetry("openrouter_free_tool_models_discovered", {
                    "count": len(discovered),
                    "top_models": [d.provider_id for d in discovered[:5]]
                })
                return discovered
    except Exception as e:
        logger.warning(f"Live OpenRouter free tool model discovery notice: {e}")

    if _DYNAMIC_DISCOVERY_CACHE:
        return _DYNAMIC_DISCOVERY_CACHE

    return VERIFIED_FREE_TOOL_MODELS


DEFAULT_MODEL_REGISTRY: List[Dict[str, Any]] = [
    {
        "provider_id": "openrouter/free",
        "display_name": "OpenRouter Free Auto-Router",
        "context_window": 131072,
        "supports_tool_calling": True,
        "supports_structured_output": True,
        "category": "cloud",
    },
]


class LLMProvider:
    """
    Unified async LLM interface backed by OpenRouter and LiteLLM.

    Provides:
    - Dynamic OpenRouter Cloud model registry with live free tool-calling discovery
    - Resilient fallback chain and circuit breaking
    - Structured JSON outputs for tool calling, intent classification, and reasoning
    """

    def __init__(self) -> None:
        self._registry: Dict[str, LLMProviderConfig] = {}
        self._circuit_breakers: Dict[str, float] = {}
        self._http_client: Optional[httpx.AsyncClient] = None

        # Seed with verified free tool models and standard models
        for m_cfg in VERIFIED_FREE_TOOL_MODELS:
            self._registry[m_cfg.provider_id] = m_cfg

        # Dynamic Discovery of free tool-capable models
        dynamic_free = discover_openrouter_free_tool_models()
        for model_cfg in dynamic_free:
            self._registry[model_cfg.provider_id] = model_cfg


        # Determine active model ID
        configured_model = settings.active_model_id
        if configured_model and configured_model in self._registry:
            self._active_model_id = configured_model
        elif configured_model and configured_model == "auto" and self._registry:
            self._active_model_id = list(self._registry.keys())[0]
            settings.active_model_id = self._active_model_id
        elif self._registry:
            self._active_model_id = list(self._registry.keys())[0]
            settings.active_model_id = self._active_model_id
        else:
            self._active_model_id = "openrouter/free"

        # Setup fallback chain
        if settings.llm_fallback_chain:
            self._fallback_chain = list(settings.llm_fallback_chain)
        else:
            self._fallback_chain = list(self._registry.keys())

        log_debug_telemetry("llm_provider_initialized", {
            "active_model": self._active_model_id,
            "registered_models": list(self._registry.keys()),
            "openrouter_base_url": settings.openrouter_base_url,
        })

    @property
    def active_model_id(self) -> str:
        return self._active_model_id

    def get_active_model(self) -> LLMProviderConfig:
        return self._registry.get(self._active_model_id, list(self._registry.values())[0] if self._registry else None)

    def set_active_model(self, provider_id: str) -> LLMProviderConfig:
        # Normalize openrouter prefix if omitted or mismatched
        target_id = provider_id
        normalized_id = normalize_openrouter_model_id(provider_id)
        if target_id not in self._registry and normalized_id in self._registry:
            target_id = normalized_id
        elif not target_id.startswith("openrouter/"):
            candidate = f"openrouter/{target_id}"
            if candidate in self._registry:
                target_id = candidate

        if target_id not in self._registry:
            for reg_id in self._registry.keys():
                if normalize_openrouter_model_id(reg_id) == normalized_id:
                    target_id = reg_id
                    break

        if target_id not in self._registry:
            raise ValueError(f"Model '{provider_id}' not in registry. Available: {list(self._registry.keys())}")
        from core.free_models import require_free_model
        require_free_model(target_id)
        self._active_model_id = target_id
        settings.active_model_id = normalize_openrouter_model_id(target_id)
        log_debug_telemetry("llm_model_switched", {"new_model": target_id})
        return self._registry[target_id]

    def refresh_model_catalog(self, force: bool = False) -> List[LLMProviderConfig]:
        """Dynamically refresh discovered free tool-calling models from OpenRouter."""
        dynamic_free = discover_openrouter_free_tool_models(force_refresh=force)
        for model_cfg in dynamic_free:
            self._registry[model_cfg.provider_id] = model_cfg
        # Update fallback chain
        self._fallback_chain = list(self._registry.keys())
        return list(self._registry.values())

    def get_circuit_breaker_status(self) -> Dict[str, float]:
        now = time.time()
        return {m: round(max(0.0, exp - now), 1) for m, exp in self._circuit_breakers.items() if exp > now}

    def list_available_models(self) -> List[LLMProviderConfig]:
        return list(self._registry.values())

    def register_model(self, config: LLMProviderConfig) -> None:
        self._registry[config.provider_id] = config

    @staticmethod
    def _shared_api_key() -> str:
        return settings.openrouter_api_key or os.environ.get("OPENROUTER_API_KEY", "")

    def _get_api_key(self, custom_key: Optional[str] = None) -> str:
        if custom_key and custom_key.strip():
            return custom_key.strip()
        return settings.openrouter_api_key or os.environ.get("OPENROUTER_API_KEY", "")

    @retry(
        stop=stop_after_attempt(2),
        wait=wait_exponential(multiplier=0.5, min=0.5, max=2.0),
        retry=retry_if_exception(is_retryable_llm_error),
        reraise=True
    )
    async def generate(
        self,
        messages: List[Dict[str, str]],
        response_format: Optional[Dict[str, Any]] = None,
        temperature: Optional[float] = None,
        max_tokens: Optional[int] = None,
        model_override: Optional[str] = None,
        custom_api_key: Optional[str] = None,
        allow_degrade: bool = False,
        min_tier: str = "standard",
        **kwargs,
    ) -> LLMResponse:
        """
        Primary async generation method using LiteLLM and OpenRouter.
        Supports Task-Adaptive Decoding Profiles (Greedy Deterministic vs. Nucleus Empathy),
        JSON Schema grammar constraints, and speculative cascade fallbacks.
        """
        # Pillar 9: Token Velocity Cost Kill-Switch & Degradation Pipeline
        from core.cost_killswitch import cost_killswitch, DegradationTier
        if cost_killswitch.is_killswitch_active():
            raise RuntimeError("Operational Killswitch active: Token velocity and budget limit exceeded.")

        # Decoding Profile resolution
        dec_profile = kwargs.get("decoding_profile")
        calc_temp = temperature
        calc_top_p = kwargs.get("top_p")
        # Sent only when a caller asks: providers cap stop sequences at four, and logit_bias must be keyed by token id,
        # so the old defaults (five stops, English words) made some free providers reject the whole request.
        calc_stop = kwargs.get("stop_tokens")
        calc_logit_bias = kwargs.get("logit_bias")

        if dec_profile == DecodingProfile.GREEDY_DETERMINISTIC:
            calc_temp = 0.0
            calc_top_p = 1.0
        elif dec_profile == DecodingProfile.NUCLEUS_EMPATHY:
            calc_temp = temperature if temperature is not None else 0.35
            calc_top_p = 0.90
        elif calc_temp is None:
            calc_temp = settings.temperature

        # Pillar 11: Bi-Directional PII Tokenization Proxy
        from core.pii_proxy import pii_proxy, PIIMapping
        combined_mapping = PIIMapping()
        sanitized_messages: List[Dict[str, str]] = []
        for msg in messages:
            content = msg.get("content", "")
            if content and isinstance(content, str):
                san_text, mapping = pii_proxy.tokenize(content)
                combined_mapping.token_to_value.update(mapping.token_to_value)
                combined_mapping.value_to_token.update(mapping.value_to_token)
                sanitized_messages.append({**msg, "content": san_text})
            else:
                sanitized_messages.append(msg)

        api_key = self._get_api_key(custom_api_key or kwargs.get("api_key"))
        from core.free_models import (
            ROUTER_MODEL_ID, FreeModelRateLimited, cooldown_remaining_s, is_listed, request_model_or_none,
            require_free_model, usable_free_model,
        )
        # A visitor's own pick is honoured strictly (no silent substitution), so the model shown in the UI is
        # the model that answered. Without a pick, a short free-only fallback chain protects availability.
        # A pick OpenRouter no longer lists would only 404, so it is treated as no pick.
        picked_model = None if model_override else usable_free_model(request_model_or_none())
        # A paid or retired ACTIVE_MODEL_ID left in the environment must not take the app down; the router serves instead.
        shared_default = usable_free_model(self._active_model_id) or ROUTER_MODEL_ID
        target_model = require_free_model(model_override or picked_model or shared_default)

        # Graceful degradation under Tier 1
        if cost_killswitch.get_active_tier() == DegradationTier.TIER_1_DEGRADED:
            if not allow_degrade:
                raise RuntimeError(
                    f"High-tier model required (min_tier={min_tier}), but cost killswitch enforced degradation and allow_degrade=False."
                )
            if not target_model.endswith(":free") and "8b" not in target_model.lower():
                target_model = ROUTER_MODEL_ID

        if not api_key:
            raise ValueError("No OpenRouter API key provided.")

        if picked_model or kwargs.get("single_model"):
            models_to_try = [target_model]
        else:
            # Each extra attempt spends the shared free quota, so the chain is short and free-only.
            fallbacks = [m for m in self._fallback_chain if m != target_model and is_listed(m)]
            models_to_try = [target_model] + fallbacks[:MAX_FREE_FALLBACKS]
        if not allow_degrade:
            is_target_low_tier = "8b" in target_model.lower() or ":free" in target_model.lower()
            if not is_target_low_tier:
                models_to_try = [
                    m for m in models_to_try
                    if not ("8b" in m.lower() or ":free" in m.lower())
                ]
            if not models_to_try:
                raise RuntimeError(
                    f"No models meet the minimum tier '{min_tier}' requirements with allow_degrade=False."
                )

        last_error: Optional[Exception] = None

        for model_id in models_to_try:
            # Circuit breaker: fail-fast if model failed recently (60s cooldown)
            # Cooldowns record the shared key's quota; a shopper's own key has its own limits.
            parked_s = cooldown_remaining_s(model_id) if api_key == self._shared_api_key() else 0.0
            if parked_s > 0:
                last_error = FreeModelRateLimited(model_id, parked_s)
                continue
            if self._circuit_breakers.get(model_id, 0) > time.time():
                logger.debug(f"Circuit breaker open for {model_id}, skipping.")
                last_error = RuntimeError(f"{model_id} failed recently and is cooling down")
                continue

            try:
                res = await self._call_openrouter_direct(
                    model_id=model_id,
                    messages=sanitized_messages,
                    response_format=response_format,
                    temperature=calc_temp,
                    max_tokens=max_tokens or settings.max_tokens or 1600,
                    api_key=api_key,
                    stop_tokens=calc_stop,
                    top_p=calc_top_p,
                    logit_bias=calc_logit_bias,
                    **({"reasoning": kwargs["reasoning"]} if kwargs.get("reasoning") else {})
                )

                # Pillar 11: Reversible PII Unmasking & Post-Unmask Leak Defense
                if combined_mapping.token_to_value and res.content:
                    res.content = pii_proxy.unmask(res.content, combined_mapping)

                if res.content and isinstance(res.content, str):
                    leftover_pii = re.findall(r'\[PII_[A-Z0-9_]+\]|<PII_[A-Z0-9_]+>', res.content)
                    if leftover_pii:
                        logger.warning(
                            "Leftover unmasked PII tokens detected in LLM output (%d tokens): %s. Redacting before delivery.",
                            len(leftover_pii), leftover_pii
                        )
                        res.content = re.sub(r'\[PII_[A-Z0-9_]+\]|<PII_[A-Z0-9_]+>', '[REDACTED]', res.content)
                        log_debug_telemetry("pii_leak_redacted", {"count": len(leftover_pii)})

                from core.free_models import record_latency
                record_latency(model_id, float(getattr(res, "latency_ms", 0.0) or 0.0))

                # Pillar 9: Track real token consumption
                p_toks = res.token_usage.get("prompt_tokens", 0)
                c_toks = res.token_usage.get("completion_tokens", 0)
                from core.model_budget import caller_user_id
                # Per-user partition: one caller's burst must not degrade the assistant for everyone else.
                await cost_killswitch.arecord_usage(p_toks, c_toks, model_id=model_id, user_id=caller_user_id.get())

                # Pillar 10: Asynchronous Shadow Routing Comparator
                if not kwargs.get("is_shadow", False) and not model_id.startswith("shadow_"):
                    try:
                        from core.shadow_router import shadow_router
                        user_prompt = next((m.get("content", "") for m in reversed(messages) if m.get("role") == "user"), "")
                        if user_prompt and len(user_prompt) > 5:
                            shadow_router.dispatch_shadow(
                                request_id=f"req_{int(time.time()*1000)}",
                                prompt=user_prompt,
                                primary_model=model_id,
                                primary_output=res.content,
                                primary_latency_ms=res.latency_ms,
                            )
                    except Exception as shd_err:
                        logger.debug(f"Shadow routing dispatch notice: {shd_err}")

                return res
            except Exception as exc:
                if isinstance(exc, RetryError):
                    exc = exc.last_attempt.exception() if hasattr(exc, "last_attempt") else exc
                last_error = exc
                if isinstance(exc, FreeModelRateLimited):
                    # Cooldown is already recorded per model (or account-wide on a daily cap).
                    continue
                self._circuit_breakers[model_id] = time.time() + 60.0
                logger.warning(
                    "LLM call failed for model=%s: %s. Circuit breaker opened. Trying next.",
                    model_id, exc
                )
                err_str = str(exc)
                if "401" in err_str or "User not found" in err_str or "AuthenticationError" in type(exc).__name__:
                    logger.warning("Authentication failure detected across provider credentials. Halting model fallback loop.")
                    now_plus = time.time() + 60.0
                    for m in models_to_try:
                        self._circuit_breakers[m] = now_plus
                    break
                continue

        if isinstance(last_error, RetryError):
            last_error = last_error.last_attempt.exception() if hasattr(last_error, "last_attempt") else last_error
        logger.error(f"All models exhausted. Last error: {last_error}")
        if isinstance(last_error, FreeModelRateLimited):
            raise last_error
        raise RuntimeError(f"LLM Inference failed: {last_error}")

    async def generate_speculative_cascade(
        self,
        messages: List[Dict[str, str]],
        cross_encoder_confidence: float = 0.50,
        facet_match: bool = True,
        response_format: Optional[Dict[str, Any]] = None,
        draft_model: str = "meta-llama/llama-3.1-8b-instruct:free",
        frontier_model: Optional[str] = None,
        entropy_threshold: float = 0.65,
        **kwargs
    ) -> LLMResponse:
        """
        Speculative & cascade decoding with entropy early exit:
        1. High-Confidence Early Exit (>= 0.80): When Cross-Encoder sigmoid confidence >= 0.80 and
           facets match, synthesize directly on 8B draft model using greedy decoding.
        2. Speculative Verification (0.50 <= score < 0.80): Generate structured plan on draft model,
           compute structural entropy / schema compliance, and escalate to frontier verifier in a single pass
           only when draft entropy exceeds threshold or schema diverges.
        """
        # 1. High-Confidence Early Exit (>= 0.80)
        if cross_encoder_confidence >= 0.80 and facet_match:
            try:
                return await self.generate(
                    messages=messages,
                    response_format=response_format,
                    temperature=0.0,
                    decoding_profile=DecodingProfile.GREEDY_DETERMINISTIC,
                    model_override=draft_model,
                    **kwargs
                )
            except Exception as draft_err:
                logger.debug(f"Draft high-confidence early exit fallback: {draft_err}")

        # 2. Speculative Draft Generation
        try:
            draft_res = await self.generate(
                messages=messages,
                response_format=response_format,
                temperature=0.0,
                decoding_profile=DecodingProfile.GREEDY_DETERMINISTIC,
                model_override=draft_model,
                **kwargs
            )
            content = draft_res.content.strip()
            is_valid = True
            entropy_score = 0.25

            if response_format and response_format.get("type") in ("json_object", "json_schema"):
                try:
                    parsed = json.loads(content)
                    if not parsed or (isinstance(parsed, dict) and len(parsed) == 0):
                        is_valid = False
                        entropy_score = 0.85
                except Exception:
                    is_valid = False
                    entropy_score = 0.90

            if is_valid and entropy_score <= entropy_threshold and cross_encoder_confidence >= 0.50:
                return draft_res
        except Exception as draft_err:
            logger.debug(f"Draft speculative generation error: {draft_err}")

        # 3. Escalate to Frontier Verifier
        target_frontier = frontier_model or self._active_model_id
        return await self.generate(
            messages=messages,
            response_format=response_format,
            temperature=0.0,
            decoding_profile=DecodingProfile.GREEDY_DETERMINISTIC,
            model_override=target_frontier,
            **kwargs
        )

    async def _get_http_client(self) -> httpx.AsyncClient:
        if self._http_client is None or self._http_client.is_closed:
            self._http_client = httpx.AsyncClient(
                timeout=httpx.Timeout(20.0, connect=10.0),
                limits=httpx.Limits(max_keepalive_connections=20, max_connections=50),
            )
        return self._http_client

    async def _call_openrouter_direct(
        self,
        model_id: str,
        messages: List[Dict[str, str]],
        response_format: Optional[Dict[str, Any]],
        temperature: float,
        max_tokens: int,
        api_key: Optional[str] = None,
        stop_tokens: Optional[List[str]] = None,
        top_p: Optional[float] = None,
        logit_bias: Optional[Dict[str, float]] = None,
        reasoning: Optional[Dict[str, Any]] = None,
    ) -> LLMResponse:
        start = time.perf_counter()
        if not api_key:
            api_key = self._get_api_key()

        if not api_key:
            raise ValueError("No OpenRouter API key provided.")

        from core.free_models import (
            FreeModelRateLimited, is_daily_cap_response, mark_rate_limited, parse_retry_after_s, require_free_model,
        )
        model_name = require_free_model(model_id)
        payload: Dict[str, Any] = {
            "model": model_name,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
        }
        if response_format and "ling-3.0" not in model_id:
            payload["response_format"] = response_format
        if stop_tokens:
            payload["stop"] = stop_tokens
        if top_p is not None:
            payload["top_p"] = top_p
        if logit_bias:
            payload["logit_bias"] = logit_bias
        if reasoning:
            # Without this, reasoning models spend the whole token budget thinking and return an empty answer.
            payload["reasoning"] = reasoning

        headers = {
            "Authorization": f"Bearer {api_key}",
            "HTTP-Referer": settings.frontend_url,
            "X-Title": "Agentic Commerce",
            "Content-Type": "application/json",
        }

        client = await self._get_http_client()
        url = f"{settings.openrouter_base_url.rstrip('/')}/chat/completions"

        resp = await client.post(url, headers=headers, json=payload)
        if resp.status_code == 429:
            daily_cap = is_daily_cap_response(resp.text)
            if api_key == self._shared_api_key():
                wait = mark_rate_limited(model_id, parse_retry_after_s(resp.headers), daily_cap)
            else:
                # A shopper's own key hit its own limit: report it, but never park the model for everyone else.
                wait = max(5.0, float(parse_retry_after_s(resp.headers) or 30.0))
            raise FreeModelRateLimited(model_id, wait, daily_cap)
        if resp.status_code != 200:
            err_msg = resp.text
            raise RuntimeError(f"OpenRouter API call failed ({resp.status_code}): {err_msg}")

        data = resp.json()
        latency = (time.perf_counter() - start) * 1000.0

        choices = data.get("choices", [])
        if not choices:
            raise RuntimeError("OpenRouter API returned no choices in response.")

        first_choice = choices[0]
        content = first_choice.get("message", {}).get("content", "") or ""
        finish_reason = first_choice.get("finish_reason", "stop")

        # Post-process to fix models that refuse to output empty final_answer when calling tools
        try:
            parsed = json.loads(content)
            if parsed.get("action") and parsed.get("action") != "HALT":
                if parsed.get("final_answer") != "":
                    parsed["final_answer"] = ""
                    content = json.dumps(parsed)
        except Exception:
            pass

        usage = data.get("usage", {})
        prompt_tokens = usage.get("prompt_tokens", 0)
        completion_tokens = usage.get("completion_tokens", 0)
        total_tokens = usage.get("total_tokens", prompt_tokens + completion_tokens)

        from core.free_models import display_name_for
        display_name = display_name_for(model_id)

        log_debug_telemetry("llm_inference_completed", {
            "model": model_id,
            "latency_ms": round(latency, 2),
            "prompt_tokens": prompt_tokens,
            "completion_tokens": completion_tokens,
        })

        return LLMResponse(
            content=content.strip(),
            model_profile=display_name,
            latency_ms=round(latency, 2),
            token_usage={
                "prompt_tokens": prompt_tokens,
                "completion_tokens": completion_tokens,
                "total_tokens": total_tokens,
            },
            finish_reason=finish_reason,
        )

    # Backwards-compatible alias
    _call_litellm = _call_openrouter_direct

    async def generate_agent_response(
        self,
        system_prompt: str,
        user_query: str,
        context: str,
        **kwargs
    ) -> Dict[str, Any]:
        """
        Async native method with Dynamic Context Assembler (Pillar 1).
        Converts (system_prompt, user_query, context) -> budgeted messages.
        """
        from core.context_assembler import context_assembler
        doc_snippet = [{"id": "context_doc", "content": context}] if context else []
        assembled = context_assembler.assemble(
            system_prompt=system_prompt,
            user_query=user_query,
            retrieved_documents=doc_snippet,
            override_max_tokens=kwargs.get("max_tokens", 4096)
        )

        try:
            result = await self.generate(assembled.messages, **kwargs)
        except RetryError as re_err:
            underlying = re_err.last_attempt.exception() if hasattr(re_err, "last_attempt") else re_err
            logger.error("LLM retries exhausted in generate_agent_response: %s", underlying)
            raise RuntimeError(f"LLM Inference failed: {underlying}") from underlying

        return {
            "response": result.content,
            "latency_ms": result.latency_ms,
            "model_profile": result.model_profile,
            "quantization": "openrouter-cloud",
            "context_budget_utilization_pct": assembled.budget_utilization_pct,
            "context_tokens": assembled.total_tokens
        }


# Module-level singleton
llm_provider = LLMProvider()






