"""Free-tier OpenRouter model catalog, per-request model selection and rate-limit cooldowns.

The deployment uses one shared OpenRouter key on the free tier (roughly 20 requests/minute and a small daily
cap across all free models), so three things live here:
  * a hard free-only gate: an id is usable only if OpenRouter guarantees it costs nothing (`:free` suffix or the
    `openrouter/free` router). Anything else is refused before a request is built.
  * the live catalog of free text models, cached with stale-on-error so a catalog outage never blocks picking.
  * cooldowns: a 429 on one model parks that model (or every free model on a daily-cap hit) so we stop spending
    the shared quota on calls that are certain to fail, and the picker can show which models are busy.
"""
from __future__ import annotations

import asyncio
import contextvars
import re
import time
from dataclasses import dataclass, asdict
from typing import Any, Dict, List, Optional

import httpx

from core.config import ROUTER_MODEL_ID, is_free_model_id, normalize_openrouter_model_id, settings
from core.telemetry import log_debug_telemetry

CATALOG_TTL_S = 600.0
CATALOG_TIMEOUT_S = 6.0
MIN_COOLDOWN_S = 5.0
MAX_COOLDOWN_S = 3600.0
DEFAULT_RATE_LIMIT_COOLDOWN_S = 30.0

# Set per request by ModelSelectionMiddleware; read by LLMProvider.generate.
requested_model: contextvars.ContextVar[Optional[str]] = contextvars.ContextVar("requested_model", default=None)


class FreeModelOnlyError(ValueError):
    """Raised when a non-free model id reaches an inference path."""


class FreeModelRateLimited(RuntimeError):
    """The free tier rejected the call; `retry_after_s` says when the model is worth trying again."""

    def __init__(self, model_id: str, retry_after_s: float, daily_cap: bool = False) -> None:
        self.model_id = model_id
        self.retry_after_s = retry_after_s
        self.daily_cap = daily_cap
        super().__init__(f"OpenRouter rate limit (429) for {model_id}; retry in {retry_after_s:.0f}s")


@dataclass(frozen=True)
class FreeModel:
    id: str
    name: str
    context_length: int
    json_mode: bool


def canonical_model_id(model_id: Optional[str]) -> str:
    return normalize_openrouter_model_id(model_id)


def require_free_model(model_id: Optional[str]) -> str:
    if not is_free_model_id(model_id):
        raise FreeModelOnlyError(f"Model '{model_id}' is not a free OpenRouter model; paid models are disabled.")
    return canonical_model_id(model_id)


# --- cooldowns -------------------------------------------------------------------------------------------------
_cooldown_until: Dict[str, float] = {}
_global_cooldown_until: float = 0.0


def mark_rate_limited(model_id: str, retry_after_s: Optional[float], daily_cap: bool = False) -> float:
    """Park a model after a 429. A daily-cap response parks every free model because the quota is account-wide."""
    global _global_cooldown_until
    wait = DEFAULT_RATE_LIMIT_COOLDOWN_S if retry_after_s is None else retry_after_s
    wait = min(max(wait, MIN_COOLDOWN_S), MAX_COOLDOWN_S)
    until = time.time() + wait
    if daily_cap:
        _global_cooldown_until = max(_global_cooldown_until, until)
    else:
        _cooldown_until[canonical_model_id(model_id)] = max(_cooldown_until.get(canonical_model_id(model_id), 0.0), until)
    log_debug_telemetry("free_model_cooldown", {"model": model_id, "wait_s": round(wait, 1), "daily_cap": daily_cap})
    return wait


def cooldown_remaining_s(model_id: str) -> float:
    now = time.time()
    until = max(_cooldown_until.get(canonical_model_id(model_id), 0.0), _global_cooldown_until)
    return max(0.0, until - now)


def daily_limit_remaining_s() -> float:
    """Seconds until the account-wide daily free allowance is worth trying again; 0 when it isn't used up."""
    return max(0.0, _global_cooldown_until - time.time())


def parse_retry_after_s(headers: Any) -> Optional[float]:
    """Seconds to wait from `Retry-After` or OpenRouter's `X-RateLimit-Reset` (epoch milliseconds)."""
    try:
        raw = headers.get("retry-after")
        if raw:
            return float(raw)
        reset = headers.get("x-ratelimit-reset")
        if reset:
            value = float(reset)
            seconds = value / 1000.0 - time.time() if value > 1e11 else value - time.time()
            return max(0.0, seconds)
    except (TypeError, ValueError):
        return None
    return None


def is_daily_cap_response(body: str) -> bool:
    lowered = (body or "").lower()
    return "per-day" in lowered or "per day" in lowered or "daily" in lowered


# --- catalog ---------------------------------------------------------------------------------------------------
_catalog: List[FreeModel] = []
_catalog_at: float = 0.0
_catalog_lock: Optional[asyncio.Lock] = None


def _parse_catalog(rows: List[Dict[str, Any]]) -> List[FreeModel]:
    found: List[FreeModel] = []
    for row in rows:
        mid = str(row.get("id") or "")
        pricing = row.get("pricing") or {}
        try:
            zero_priced = float(pricing.get("prompt") or 0.0) == 0.0 and float(pricing.get("completion") or 0.0) == 0.0
        except (TypeError, ValueError):
            zero_priced = False
        modalities = (row.get("architecture") or {}).get("output_modalities") or ["text"]
        if not (zero_priced and is_free_model_id(mid) and modalities == ["text"]):
            continue
        params = row.get("supported_parameters") or []
        found.append(FreeModel(
            id=canonical_model_id(mid),
            name=str(row.get("name") or mid),
            context_length=int(row.get("context_length") or 0),
            json_mode="response_format" in params or "structured_outputs" in params,
        ))
    # The router first (best default under a shared quota), then the largest context windows.
    found.sort(key=lambda m: (m.id != ROUTER_MODEL_ID, -m.context_length, m.id))
    return found


async def _fetch_catalog() -> List[FreeModel]:
    headers = {"User-Agent": "AgenticCommerce/1.0"}
    async with httpx.AsyncClient(timeout=CATALOG_TIMEOUT_S) as client:
        resp = await client.get(f"{settings.openrouter_base_url.rstrip('/')}/models", headers=headers)
    resp.raise_for_status()
    return _parse_catalog(resp.json().get("data", []))


def _router_only() -> List[FreeModel]:
    return [FreeModel(id=ROUTER_MODEL_ID, name="OpenRouter Free Router", context_length=200000, json_mode=True)]


async def get_free_models(force: bool = False) -> List[FreeModel]:
    """Live free-model catalog; serves the last good copy when OpenRouter is unreachable."""
    global _catalog, _catalog_at, _catalog_lock
    now = time.time()
    if _catalog and not force and now - _catalog_at < CATALOG_TTL_S:
        return _catalog
    if _catalog_lock is None:
        _catalog_lock = asyncio.Lock()
    async with _catalog_lock:
        if _catalog and not force and time.time() - _catalog_at < CATALOG_TTL_S:
            return _catalog
        try:
            fetched = await _fetch_catalog()
            if fetched:
                _catalog, _catalog_at = fetched, time.time()
                log_debug_telemetry("free_model_catalog_refreshed", {"count": len(fetched)})
        except Exception as exc:
            log_debug_telemetry("free_model_catalog_error", {"error": type(exc).__name__})
            # Retry soon instead of waiting a full TTL, but keep serving what we have.
            _catalog_at = time.time() - CATALOG_TTL_S + 30.0 if _catalog else 0.0
        return _catalog or _router_only()


def catalog_snapshot() -> List[Dict[str, Any]]:
    models = _catalog or _router_only()
    return [{**asdict(m), "busy_for_s": round(cooldown_remaining_s(m.id))} for m in models]


def display_name_for(model_id: str) -> str:
    canonical = canonical_model_id(model_id)
    for m in _catalog:
        if m.id == canonical:
            return m.name
    return canonical


def is_listed(model_id: Optional[str]) -> bool:
    """OpenRouter still offers this free model. Unknown (no catalog fetched yet) counts as listed."""
    if not model_id or not is_free_model_id(model_id):
        return False
    canonical = canonical_model_id(model_id)
    return canonical == ROUTER_MODEL_ID or not _catalog or any(m.id == canonical for m in _catalog)


def usable_free_model(model_id: Optional[str]) -> Optional[str]:
    """The model id if it is free and still listed; a retired id (e.g. a stale env default) gives None."""
    return canonical_model_id(model_id) if is_listed(model_id) else None


# --- observed latency ------------------------------------------------------------------------------------------
LATENCY_ALPHA = 0.3            # EWMA weight of the newest sample
LATENCY_MAX_AGE_S = 900.0      # older observations say little about a free model's current queue
_latency_ms: Dict[str, float] = {}
_latency_at: Dict[str, float] = {}


def record_latency(model_id: str, latency_ms: float) -> None:
    """Smoothed wall time of a finished call; a cancelled slow call is recorded at the budget it blew."""
    canonical = canonical_model_id(model_id)
    if not is_free_model_id(canonical) or latency_ms <= 0:
        return
    prev = _latency_ms.get(canonical)
    _latency_ms[canonical] = latency_ms if prev is None else prev + LATENCY_ALPHA * (latency_ms - prev)
    _latency_at[canonical] = time.time()


def fastest_recent_model(max_ms: Optional[float] = None) -> Optional[str]:
    """The free model that has answered fastest lately and is not parked, or None without fresh data."""
    now = time.time()
    best: Optional[str] = None
    best_ms = float("inf")
    for model_id, ms in _latency_ms.items():
        if now - _latency_at.get(model_id, 0.0) > LATENCY_MAX_AGE_S or cooldown_remaining_s(model_id) > 0:
            continue
        if not is_listed(model_id) or (max_ms is not None and ms > max_ms):
            continue
        if ms < best_ms:
            best, best_ms = model_id, ms
    return best


# --- ranking for agents ----------------------------------------------------------------------------------------
FAILURE_MEMORY_S = 600.0
UNPROVEN_LATENCY_MS = 7000.0   # assumed until a model has answered, so proven fast models go first
LATENCY_PRIOR_MAX_AGE_S = 86_400.0  # an observation this old still beats assuming nothing
MIN_CAPABLE_PARAMS_B = 8.0     # smaller models rarely follow a multi-step tool protocol
_SIZE_RE = re.compile(r"(?<![\d.])(\d+(?:\.\d+)?)b(?![a-z0-9])", re.IGNORECASE)
_failures: Dict[str, List[float]] = {}


def record_failure(model_id: str) -> None:
    canonical = canonical_model_id(model_id)
    now = time.time()
    _failures[canonical] = [t for t in _failures.get(canonical, []) if now - t < FAILURE_MEMORY_S][-9:] + [now]


def _recent_failures(model_id: str) -> int:
    now = time.time()
    return sum(1 for t in _failures.get(model_id, []) if now - t < FAILURE_MEMORY_S)


def _expected_latency_ms(model_id: str) -> float:
    ms, age = _latency_ms.get(model_id), time.time() - _latency_at.get(model_id, 0.0)
    if ms is None or age > LATENCY_PRIOR_MAX_AGE_S:
        return UNPROVEN_LATENCY_MS
    # A stale figure keeps its order but moves toward the guess, so a queue that has since cleared gets another chance.
    return ms if age <= LATENCY_MAX_AGE_S else (ms + UNPROVEN_LATENCY_MS) / 2


def health_snapshot() -> Dict[str, Any]:
    now = time.time()
    return {
        "latency": {m: [round(ms, 1), at] for m, ms in _latency_ms.items()
                    if now - (at := _latency_at.get(m, 0.0)) <= LATENCY_PRIOR_MAX_AGE_S},
        "failures": {m: recent for m, ts in _failures.items() if (recent := [t for t in ts if now - t < FAILURE_MEMORY_S])},
    }


def restore_health(saved: Any) -> None:
    """Merge a saved snapshot; anything this process has already observed is newer and wins."""
    if not isinstance(saved, dict):
        return
    latency, failures = saved.get("latency"), saved.get("failures")
    for model_id, entry in (latency.items() if isinstance(latency, dict) else ()):
        if model_id not in _latency_ms and isinstance(entry, list) and len(entry) == 2 and all(isinstance(v, (int, float)) for v in entry):
            _latency_ms[model_id], _latency_at[model_id] = float(entry[0]), float(entry[1])
    for model_id, times in (failures.items() if isinstance(failures, dict) else ()):
        if model_id not in _failures and isinstance(times, list):
            _failures[model_id] = [float(t) for t in times if isinstance(t, (int, float))]


def supports_json_mode(model_id: str) -> bool:
    canonical = canonical_model_id(model_id)
    known = next((m for m in _catalog if m.id == canonical), None)
    return known.json_mode if known else canonical == ROUTER_MODEL_ID


def ranked_models() -> List[str]:
    """Listed free models, best first: few recent failures, big enough for tool use, then quickest. The shared
    router goes last because it can hand the request to any model, including ones that just failed."""
    def key(m: FreeModel):
        size = _SIZE_RE.search(m.id)
        too_small = bool(size and float(size.group(1)) < MIN_CAPABLE_PARAMS_B)
        return (m.id == ROUTER_MODEL_ID, too_small, _recent_failures(m.id), _expected_latency_ms(m.id), -m.context_length)
    ordered = [m.id for m in sorted(_catalog, key=key)]
    return ordered or [ROUTER_MODEL_ID]


def default_model_id() -> str:
    return usable_free_model(settings.active_model_id) or ROUTER_MODEL_ID


def request_model_or_none() -> Optional[str]:
    """Free model chosen for the current request, if any."""
    value = requested_model.get()
    return value if is_free_model_id(value) else None
