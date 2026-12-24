"""Ask a free model for a usable answer, moving on to another free model when one is busy or incoherent and racing a
second one when the first is slow.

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
from core import model_budget, model_health
from core.telemetry import log_debug_telemetry

MIN_ATTEMPT_S = 1.0
MAX_BUSY_WAIT_S = 12.0
MIN_AFTER_WAIT_S = 6.0
# Usable free models answer in about 5-15s and a stuck one hangs until its timeout. Asking a second model after this
# long costs one request on slow turns only, and replaces a 25s wait with the quicker of the two.
HEDGE_AFTER_S = 8.0
MAX_PARALLEL_MODELS = 2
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
        if self.error_code == "USER_DAILY_LIMIT":
            return ("You've used today's share of the store's free AI allowance; it resets at midnight UTC. "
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
    cached: bool = False
    # Pass to model_budget.forget() when a later check rejects this reply, so the prompt is answered live next time.
    cache_key: Optional[str] = None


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
    # The catalog is cached for 10 minutes and keeps the last good list when OpenRouter is unreachable.
    await asyncio.gather(get_free_models(), model_health.load_once())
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


async def ask_model(messages: List[Dict[str, str]], parse: Callable[[str], Any], *, budget_s: float,
                    user_id: Optional[str] = None, **options: Any) -> ModelReply:
    """One usable answer within `budget_s`. If every model is busy but one frees up within seconds, wait for it once.
    `user_id` is the verified caller: live calls count against their daily share of the free quota."""
    token = model_budget.caller_user_id.set(user_id) if user_id else None
    try:
        hit = await _from_cache(messages, parse, **options)
        if hit is not None:
            return hit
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
    finally:
        if token is not None:
            model_budget.caller_user_id.reset(token)


def _key_for(messages: List[Dict[str, str]], options: Dict[str, Any]) -> str:
    from core.free_models import requested_model
    return model_budget.cache_key(
        messages, temperature=options.get("temperature", 0.0), max_tokens=options.get("max_tokens", 0),
        expects_json=options.get("expects_json", True), pinned_model=requested_model.get(),
    )


async def _from_cache(messages: List[Dict[str, str]], parse: Callable[[str], Any], **options: Any) -> Optional[ModelReply]:
    key = _key_for(messages, options)
    t0 = time.perf_counter()
    entry = await model_budget.cached_reply(key)
    if entry is None:
        return None
    try:
        # The same check a live reply gets; a reply that no longer passes (its bounds changed) is answered live.
        value = parse(entry["raw"])
    except Exception as exc:
        log_debug_telemetry("model_cache_reply_rejected", {"error": type(exc).__name__})
        await model_budget.forget(key)
        return None
    log_debug_telemetry("model_cache_hit", {"model": entry.get("model")})
    return ModelReply(value=value, model_id=str(entry.get("model") or ""), model_profile=str(entry.get("profile") or ""),
                      latency_ms=(time.perf_counter() - t0) * 1000.0, cached=True, cache_key=key)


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
    free_at: Dict[str, float] = {}

    async def try_model(model_id: str) -> Tuple[Any, str, Any]:
        """(parsed value, raw reply, response), or the exception that ruled this model out."""
        conversation = list(messages)
        last: Optional[BaseException] = None
        for try_no in range(2):
            remaining = deadline - time.perf_counter()
            if last is not None and remaining < MIN_ATTEMPT_S:
                break
            kwargs: Dict[str, Any] = {}
            if expects_json and supports_json_mode(model_id):
                kwargs["response_format"] = {"type": "json_object"}
            await model_budget.charge_live_call(own_key=bool(custom_api_key))
            raw = ""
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
                last = exc = _unwrap(raised)
                spent_ms = (time.perf_counter() - t0) * 1000.0
                attempts.append({"model": model_id, "failure": _failure_code(exc), "ms": round(spent_ms)})
                log_debug_telemetry("model_attempt_failed", {**attempts[-1], "detail": str(exc)[:160]})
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
            return value, raw, resp
        raise last if last is not None else TimeoutError()

    waiting = list(models)
    running: Dict["asyncio.Task[Tuple[Any, str, Any]]", Tuple[str, float]] = {}
    last: BaseException = RuntimeError("no attempt")
    stopped: Optional[AgentUnavailable] = None  # out of quota: start nothing new, but let a call already made finish
    slow_failures = 0
    try:
        while True:
            time_left = deadline - time.perf_counter()
            can_start = bool(waiting) and stopped is None and slow_failures < MAX_SLOW_FAILURES and (
                time_left >= MIN_ATTEMPT_S or not (attempts or running))
            if can_start and len(running) < MAX_PARALLEL_MODELS:
                model_id = waiting.pop(0)
                running[asyncio.create_task(try_model(model_id))] = (model_id, time.perf_counter())
                can_start = bool(waiting) and len(running) < MAX_PARALLEL_MODELS
            if not running:
                break
            done, _ = await asyncio.wait(running, timeout=HEDGE_AFTER_S if can_start else None,
                                         return_when=asyncio.FIRST_COMPLETED)
            for task in done:
                model_id, _ = running.pop(task)
                error = task.exception()
                if error is None:
                    value, raw, resp = task.result()
                    now = time.perf_counter()
                    for other_id, began in running.values():
                        if now - began >= HEDGE_AFTER_S:
                            record_latency(other_id, (now - began) * 1000.0)
                    _answering_model.set(model_id)
                    profile = str(getattr(resp, "model_profile", "") or model_id)
                    key = _key_for(messages, {"temperature": temperature, "max_tokens": max_tokens, "expects_json": expects_json})
                    await model_budget.store_reply(key, raw, model_id, profile)
                    return ModelReply(
                        value=value, model_id=model_id, model_profile=profile, latency_ms=(time.perf_counter() - start) * 1000.0,
                        token_usage=usage if isinstance(usage := getattr(resp, "token_usage", None), dict) else {},
                        attempts=attempts, cache_key=key,
                    )
                if isinstance(error, model_budget.QuotaExceeded):
                    stopped = AgentUnavailable("USER_DAILY_LIMIT", error.retry_after_s, picked, attempts)
                    stopped.__cause__ = error
                    continue
                last = error
                if isinstance(error, FreeModelRateLimited):
                    if error.daily_cap:
                        stopped = AgentUnavailable("DAILY_LIMIT", error.retry_after_s, picked, attempts)
                        stopped.__cause__ = error
                else:
                    slow_failures += 1
    finally:
        for task in running:
            if not task.cancel():
                task.exception()  # finished in the same tick as the winner; read it so asyncio doesn't log it as lost
        if attempts or running or waiting != models:
            model_health.save_soon()
    if stopped is not None:
        raise stopped

    # When busy models outnumber broken ones, waiting is what helps, so that is the reason worth giving.
    busy = [a for a in attempts if a["failure"] == "MODEL_RATE_LIMITED"]
    code = "MODEL_RATE_LIMITED" if len(busy) * 2 > len(attempts) else _failure_code(last)
    # Can be 0: the first busy model may free up while the others are being tried.
    retry = max(0.0, min(free_at.values()) - time.perf_counter()) if code == "MODEL_RATE_LIMITED" else None
    raise AgentUnavailable(code, retry, picked, attempts) from last


__all__ = ["AgentUnavailable", "ModelReply", "ROUTER_MODEL_ID", "UnusableReply", "ask_model", "first_json_object", "strip_reasoning"]
