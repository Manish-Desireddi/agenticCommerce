"""Ask a free model for a usable answer, moving on to another free model when one is busy, slow or incoherent.

Every agent goes through `ask_model`. The caller supplies `parse`, which turns the reply into a value or raises
`UnusableReply`; a reply only counts once it parses. A visitor's own model pick is honoured strictly: it is retried
but never swapped. When nothing usable comes back `AgentUnavailable` is raised with a reason a shopper can read.
There is no scripted answer to fall back to.
"""
from __future__ import annotations

import asyncio
import json
import re
import time
from contextvars import ContextVar
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional, Tuple

from core.free_models import (
    ROUTER_MODEL_ID,
    FreeModelRateLimited,
    cooldown_remaining_s,
    daily_limit_remaining_s,
    get_free_models,
    ranked_models,
    record_failure,
    record_latency,
    request_model_or_none,
    supports_json_mode,
    usable_free_model,
)
from core.telemetry import log_debug_telemetry

MIN_ATTEMPT_S = 1.0
MAX_BUSY_WAIT_S = 12.0
MIN_AFTER_WAIT_S = 6.0
MAX_SLOW_FAILURES = 4   # models that took time and failed; an instant "busy" refusal costs nothing, so those are not counted

# The model that last answered in this request. An agent called as a tool starts with it instead of rediscovering, at
# 15-25s a miss, which free models are up right now.
_answering_model: ContextVar[Optional[str]] = ContextVar("answering_model", default=None)

_THINK_RE = re.compile(r"<think(?:ing)?>.*?</think(?:ing)?>", re.DOTALL | re.IGNORECASE)


class UnusableReply(ValueError):
    """The model answered, but not with something the agent can act on. `str(exc)` is fed back to the model."""


class AgentUnavailable(RuntimeError):
    """No free model produced a usable answer. `error_code` is for logs, `customer_message` for the shopper."""

    def __init__(self, error_code: str, retry_after_s: Optional[float] = None, picked: bool = False,
                 attempts: Optional[List[Dict[str, Any]]] = None) -> None:
        super().__init__(error_code)
        self.error_code = error_code
        self.retry_after_s = retry_after_s
        self.picked = picked
        self.attempts = attempts or []

    @property
    def customer_message(self) -> str:
        wait = f"about {max(1, round(self.retry_after_s))} seconds" if self.retry_after_s else "a moment"
        if self.error_code == "DAILY_LIMIT":
            return ("Today's free AI allowance is used up, so the assistant can't answer until it resets at midnight UTC. "
                    "Browsing, cart and checkout still work, and you can add your own free OpenRouter key in Settings.")
        if self.error_code == "COST_KILLSWITCH_ACTIVE":
            return "The assistant is paused because its usage limit was reached. Please try again later."
        if self.picked:
            reason = {
                "MODEL_RATE_LIMITED": "is at its free request limit",
                "LLM_TIMEOUT": "took too long to answer",
                "UNUSABLE_OUTPUT": "didn't give a usable answer",
            }.get(self.error_code, "isn't responding")
            return f"The AI model you picked {reason}. Try again in {wait} or pick another model in Settings."
        reason = {
            "MODEL_RATE_LIMITED": "Every free AI model is busy right now",
            "LLM_TIMEOUT": "The free AI models are answering too slowly right now",
            "UNUSABLE_OUTPUT": "The free AI models couldn't give a reliable answer to that",
        }.get(self.error_code, "The AI models aren't responding right now")
        return f"{reason}. Please try again in {wait}."


@dataclass
class ModelReply:
    value: Any
    model_id: str
    model_profile: str
    latency_ms: float
    token_usage: Dict[str, int] = field(default_factory=dict)
    attempts: List[Dict[str, Any]] = field(default_factory=list)


def strip_reasoning(raw: str) -> str:
    text = _THINK_RE.sub("", raw or "")
    # An unclosed tag means the reasoning ran straight into the answer; keep only what follows a stray closer.
    return re.split(r"</think(?:ing)?>", text, flags=re.IGNORECASE)[-1].strip()


def first_json_object(raw: str) -> Dict[str, Any]:
    """The first complete JSON object in a reply, ignoring code fences, reasoning and surrounding prose."""
    text = strip_reasoning(raw)
    decoder = json.JSONDecoder(strict=False)
    best: Optional[Dict[str, Any]] = None
    pos = text.find("{")
    while pos != -1:
        try:
            value, end = decoder.raw_decode(text, pos)
        except json.JSONDecodeError:
            pos = text.find("{", pos + 1)
            continue
        if isinstance(value, dict) and value:
            best = value
            break
        pos = text.find("{", max(end, pos + 1))
    if best is None:
        raise UnusableReply("The reply was empty." if not text else "The reply did not contain a JSON object.")
    return best


def _failure_code(exc: BaseException) -> str:
    if isinstance(exc, FreeModelRateLimited):
        return "DAILY_LIMIT" if exc.daily_cap else "MODEL_RATE_LIMITED"
    if isinstance(exc, (asyncio.TimeoutError, TimeoutError)):
        return "LLM_TIMEOUT"
    if isinstance(exc, UnusableReply):
        return "UNUSABLE_OUTPUT"
    return "LLM_ERROR"


def _unwrap(exc: BaseException) -> BaseException:
    last = getattr(exc, "last_attempt", None)
    try:
        return (last.exception() or exc) if last is not None else exc
    except Exception:
        return exc


async def _candidates(own_key: bool) -> Tuple[List[str], bool]:
    if not own_key and daily_limit_remaining_s() > 0:
        raise AgentUnavailable("DAILY_LIMIT", daily_limit_remaining_s())
    await get_free_models()  # cached for 10 minutes; keeps the last good list when OpenRouter is unreachable
    picked = usable_free_model(request_model_or_none())
    if picked:
        return [picked], True
    ranked = ranked_models()
    prefer = _answering_model.get()
    if prefer and prefer in ranked:
        ranked.remove(prefer)
        ranked.insert(0, prefer)
    if not own_key:
        ready = [m for m in ranked if cooldown_remaining_s(m) <= 0]
        if not ready:
            waits = [cooldown_remaining_s(m) for m in ranked] or [30.0]
            raise AgentUnavailable("MODEL_RATE_LIMITED", min(waits))
        ranked = ready
    return ranked, False


async def ask_model(messages: List[Dict[str, str]], parse: Callable[[str], Any], *, budget_s: float, **options: Any) -> ModelReply:
    """One usable answer within `budget_s`. If every model is busy but one frees up within seconds, wait for it once."""
    start = time.perf_counter()
    try:
        return await _ask_once(messages, parse, budget_s=budget_s, **options)
    except AgentUnavailable as exc:
        left = budget_s - (time.perf_counter() - start)
        wait = exc.retry_after_s
        if exc.error_code != "MODEL_RATE_LIMITED" or wait is None or wait > MAX_BUSY_WAIT_S or left < wait + MIN_AFTER_WAIT_S:
            raise
        await asyncio.sleep(wait + 0.2)
        return await _ask_once(messages, parse, budget_s=left - wait - 0.2, **options)


async def _ask_once(
    messages: List[Dict[str, str]],
    parse: Callable[[str], Any],
    *,
    llm: Any,
    budget_s: float,
    attempt_timeout_s: float,
    max_tokens: int,
    temperature: float = 0.0,
    custom_api_key: Optional[str] = None,
    expects_json: bool = True,
) -> ModelReply:
    start = time.perf_counter()
    deadline = start + budget_s
    models, picked = await _candidates(bool(custom_api_key))
    attempts: List[Dict[str, Any]] = []
    last: BaseException = RuntimeError("no attempt")
    slow_failures = 0
    free_at: Dict[str, float] = {}

    for model_id in models:
        conversation = list(messages)
        for try_no in range(2):
            remaining = deadline - time.perf_counter()
            if remaining < MIN_ATTEMPT_S and attempts:
                break
            kwargs: Dict[str, Any] = {}
            if expects_json and supports_json_mode(model_id):
                kwargs["response_format"] = {"type": "json_object"}
            t0 = time.perf_counter()
            try:
                resp = await asyncio.wait_for(
                    llm.generate(
                        messages=conversation, temperature=temperature, max_tokens=max_tokens,
                        model_override=model_id, single_model=True, allow_degrade=False, min_tier="standard",
                        reasoning={"effort": "low", "exclude": True}, custom_api_key=custom_api_key, **kwargs,
                    ),
                    timeout=max(0.01, min(attempt_timeout_s, remaining)),
                )
                raw = str(getattr(resp, "content", "") or "")
                value = parse(raw)
            except asyncio.CancelledError:
                raise
            except Exception as raised:
                exc = _unwrap(raised)
                last = exc
                spent_ms = (time.perf_counter() - t0) * 1000.0
                attempts.append({"model": model_id, "failure": _failure_code(exc), "ms": round(spent_ms)})
                log_debug_telemetry("model_attempt_failed", {**attempts[-1], "detail": str(exc)[:160]})
                if isinstance(exc, FreeModelRateLimited) and exc.daily_cap:
                    raise AgentUnavailable("DAILY_LIMIT", exc.retry_after_s, picked, attempts) from exc
                if isinstance(exc, FreeModelRateLimited):
                    free_at[model_id] = time.perf_counter() + max(exc.retry_after_s or 0.0, cooldown_remaining_s(model_id))
                else:
                    record_failure(model_id)
                if isinstance(exc, UnusableReply) and try_no == 0:
                    conversation = list(messages) + [
                        {"role": "assistant", "content": raw[:1500] or "(empty)"},
                        {"role": "user", "content": f"That reply can't be used: {exc} Answer again in exactly the required format."},
                    ]
                    continue
                if picked and try_no == 0 and not isinstance(exc, (FreeModelRateLimited, asyncio.TimeoutError, TimeoutError)):
                    continue
                break
            record_latency(model_id, (time.perf_counter() - t0) * 1000.0)
            _answering_model.set(model_id)
            return ModelReply(
                value=value, model_id=model_id, model_profile=str(getattr(resp, "model_profile", "") or model_id),
                latency_ms=(time.perf_counter() - start) * 1000.0,
                token_usage=usage if isinstance(usage := getattr(resp, "token_usage", None), dict) else {}, attempts=attempts,
            )
        slow_failures += not isinstance(last, FreeModelRateLimited)
        if deadline - time.perf_counter() < MIN_ATTEMPT_S or slow_failures >= MAX_SLOW_FAILURES:
            break

    # When busy models outnumber broken ones, waiting is what helps, so that is the reason worth giving.
    busy = [a for a in attempts if a["failure"] == "MODEL_RATE_LIMITED"]
    code = "MODEL_RATE_LIMITED" if len(busy) * 2 > len(attempts) else _failure_code(last)
    # Can be 0: the first busy model may free up while the others are being tried.
    retry = max(0.0, min(free_at.values()) - time.perf_counter()) if code == "MODEL_RATE_LIMITED" else None
    raise AgentUnavailable(code, retry, picked, attempts) from last


__all__ = ["AgentUnavailable", "ModelReply", "ROUTER_MODEL_ID", "UnusableReply", "ask_model", "first_json_object", "strip_reasoning"]
