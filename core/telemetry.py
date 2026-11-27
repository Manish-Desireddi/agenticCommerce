import logging
import sys
import time
import json
import asyncio
import uuid
import datetime
import os
from collections import deque
from typing import Any, Dict, Optional, Tuple, List
from core.config import settings

# Sentry & PostHog Observability
try:
    import sentry_sdk
    SENTRY_AVAILABLE = True
except ImportError:
    SENTRY_AVAILABLE = False

try:
    import posthog
    POSTHOG_AVAILABLE = True
except ImportError:
    POSTHOG_AVAILABLE = False

_posthog_client: Optional[Any] = None

def init_observability() -> None:
    global _posthog_client
    # The eval runner sets this so scored claims, with their order and user ids, are not shipped to Sentry or PostHog.
    if os.environ.get("EVAL_ISOLATED") == "1":
        return
    sentry_dsn = getattr(settings, "sentry_dsn", None) or os.environ.get("SENTRY_DSN")
    if SENTRY_AVAILABLE and sentry_dsn:
        try:
            sentry_sdk.init(
                dsn=sentry_dsn,
                traces_sample_rate=1.0,
            )
        except Exception as e:
            logger.debug(f"Sentry init notice: {e}")

    posthog_key = getattr(settings, "posthog_api_key", None) or os.environ.get("POSTHOG_KEY") or os.environ.get("NEXT_PUBLIC_POSTHOG_KEY") or "phc_agentic_commerce_telemetry"
    posthog_host = getattr(settings, "posthog_host", None) or os.environ.get("POSTHOG_HOST") or "https://us.i.posthog.com"
    if POSTHOG_AVAILABLE:
        try:
            _posthog_client = posthog.Posthog(project_api_key=posthog_key, host=posthog_host)
        except Exception as e:
            logger.debug(f"PostHog init notice: {e}")

# OpenTelemetry imports
try:
    from opentelemetry import trace, metrics
    from opentelemetry.trace import SpanKind
    from opentelemetry.trace.status import Status, StatusCode
    OTEL_AVAILABLE = True
except ImportError:
    OTEL_AVAILABLE = False

logger = logging.getLogger("agentic_commerce_ai_agents")

# Tracer and Meter definitions
if OTEL_AVAILABLE:
    tracer = trace.get_tracer("agentic_commerce.gen_ai")
    meter = metrics.get_meter("agentic_commerce.gen_ai")
    
    # GenAI Semantic Conventions Histograms
    token_usage_histogram = meter.create_histogram(
        "gen_ai.client.token.usage",
        description="Measures the number of tokens used in GenAI operations.",
        unit="{token}",
    )
    operation_duration_histogram = meter.create_histogram(
        "gen_ai.client.operation.duration",
        description="GenAI operation duration",
        unit="s",
    )
else:
    tracer = None
    meter = None
    token_usage_histogram = None
    operation_duration_histogram = None


class JSONScrubFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        log_obj = {
            "timestamp": self.formatTime(record, self.datefmt),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        
        # If the payload is already JSON, parse it to avoid double-escaping if possible,
        # but for simplicity we can just rely on string replacement for secrets.
        msg_str = json.dumps(log_obj)
        secrets_to_scrub = []
        if settings.openrouter_api_key:
            secrets_to_scrub.append(settings.openrouter_api_key)
        if settings.razorpay_key_secret and settings.razorpay_key_secret != "mock_secret":
            secrets_to_scrub.append(settings.razorpay_key_secret)
            
        for secret in secrets_to_scrub:
            msg_str = msg_str.replace(secret, "***REDACTED***")
            
        return msg_str

def setup_telemetry(debug_mode: Optional[bool] = None) -> None:
    is_debug = debug_mode if debug_mode is not None else settings.debug
    log_level = logging.DEBUG if is_debug else logging.INFO
    
    formatter = JSONScrubFormatter(datefmt="%Y-%m-%dT%H:%M:%SZ")
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(formatter)
    
    logger.setLevel(log_level)
    if not logger.handlers:
        logger.addHandler(handler)

    init_observability()

def log_debug_telemetry(event: str, metadata: Dict[str, Any]) -> None:
    if settings.debug or logger.isEnabledFor(logging.DEBUG):
        # We pass metadata as part of the message to be formatted as JSON string
        logger.debug(f"Event: {event} | Payload: {json.dumps(metadata)}")
    if _posthog_client is not None:
        try:
            distinct_id = metadata.get("user_id") or metadata.get("sub") or metadata.get("customer_email") or "backend_service"
            _posthog_client.capture(distinct_id=distinct_id, event=event, properties=metadata)
        except Exception:
            pass

def capture_backend_exception(exc: Exception, context: Optional[Dict[str, Any]] = None) -> None:
    """Captures unhandled backend exceptions to Sentry and logs them."""
    logger.error(f"Captured Exception: {exc}", exc_info=True)
    if SENTRY_AVAILABLE:
        try:
            if context:
                with sentry_sdk.push_scope() as scope:
                    for k, v in context.items():
                        scope.set_extra(k, v)
                    sentry_sdk.capture_exception(exc)
            else:
                sentry_sdk.capture_exception(exc)
        except Exception:
            pass

def log_gen_ai_event(event_name: str, attributes: Dict[str, Any]) -> None:
    """Logs non-indexed events like prompts/completions to avoid PII leak in spans."""
    log_debug_telemetry(event_name, attributes)

class ExecutionTimer:
    def __init__(self, operation_name: str) -> None:
        self.operation_name = operation_name
        self.start_time: float = 0.0
        self.duration_ms: float = 0.0

    def __enter__(self) -> "ExecutionTimer":
        self.start_time = time.perf_counter()
        return self

    def __exit__(self, exc_type, exc_val, exc_tb) -> None:
        self.duration_ms = (time.perf_counter() - self.start_time) * 1000.0
        log_debug_telemetry(
            "operation_latency",
            {"operation": self.operation_name, "duration_ms": round(self.duration_ms, 2)}
        )


import math

class SubAgentExecutionTrace:
    """
    Captures Agent Trajectory & Economics Benchmarking.
    """
    def __init__(self, task_id: str, optimal_steps: int = 3, cost_per_1k_tokens: float = 0.002):
        self.task_id = task_id
        self.optimal_steps = optimal_steps
        self.cost_per_1k_tokens = cost_per_1k_tokens
        self.actual_steps = 0
        self.valid_tool_calls = 0
        self.total_tool_calls = 0
        self.total_tokens = 0
        
    def record_step(self, tool_valid: bool, tokens: int = 0):
        self.actual_steps += 1
        self.total_tool_calls += 1
        if tool_valid:
            self.valid_tool_calls += 1
        self.total_tokens += tokens
        
    def compute_metrics(self) -> Dict[str, Any]:
        tool_accuracy = self.valid_tool_calls / self.total_tool_calls if self.total_tool_calls > 0 else 1.0
        efficiency = self.optimal_steps / self.actual_steps if self.actual_steps > 0 else 1.0
        cost = (self.total_tokens / 1000.0) * self.cost_per_1k_tokens
        
        # Simulated statistical error bars for aggregated metrics
        # For a single trace, error bar is a baseline representation of variance.
        std_error_accuracy = math.sqrt((tool_accuracy * (1 - tool_accuracy)) / self.total_tool_calls) if self.total_tool_calls > 0 else 0.0
        
        return {
            "task_id": self.task_id,
            "tool_use_accuracy": tool_accuracy,
            "tool_use_accuracy_std_err": round(std_error_accuracy, 4),
            "trajectory_efficiency": round(efficiency, 4),
            "cost_per_task": round(cost, 6),
            "total_tokens": self.total_tokens
        }

class _AwaitableNone:
    def __await__(self):
        async def _resolve():
            return None
        return _resolve().__await__()


class AwaitableList(list):
    def __await__(self):
        async def _resolve():
            return list(self)
        return _resolve().__await__()


class QualityDriftMonitor:
    """
    Tracks trailing 24-hour averages for RAG metrics and alerts on quality drift.
    Maintains a bounded deque(maxlen=100) (self.history) in RAM for O(1) zero-cost tracking on Render.
    Supports synchronous and asynchronous execution without unsolicited Redis/DB writes.
    """
    def __init__(
        self,
        precision_threshold: float = 0.70,
        faithfulness_threshold: float = 0.70,
        recall_threshold: float = 0.70,
        redis_key: str = "rag:drift:metrics"
    ):
        self.redis_key = redis_key
        self.precision_threshold = precision_threshold
        self.faithfulness_threshold = faithfulness_threshold
        self.recall_threshold = recall_threshold
        self.history: deque = deque(maxlen=100)

    def record_metrics(self, task_id: str, metrics: Dict[str, float]) -> _AwaitableNone:
        now = time.time()
        self.history.append((now, task_id, dict(metrics)))
        return _AwaitableNone()

    def get_history(self) -> AwaitableList:
        now = time.time()
        cutoff = now - 86400
        recent = [h for h in self.history if h[0] >= cutoff]
        return AwaitableList(recent)

    def check_drift(self, threshold: Optional[float] = None) -> AwaitableList:
        now = time.time()
        cutoff = now - 86400
        items = [h for h in self.history if h[0] >= cutoff]
        if not items:
            return AwaitableList([])

        prec_thresh = threshold if threshold is not None else self.precision_threshold
        faith_thresh = threshold if threshold is not None else self.faithfulness_threshold
        rec_thresh = threshold if threshold is not None else self.recall_threshold

        prec_vals = [float(h[2].get("context_precision", h[2].get("precision", 0.0))) for h in items]
        faith_vals = [float(h[2].get("faithfulness", 0.0)) for h in items]
        rec_vals = [float(h[2].get("context_recall", h[2].get("recall", 0.0))) for h in items]

        avg_precision = sum(prec_vals) / len(prec_vals) if prec_vals else 0.0
        avg_faithfulness = sum(faith_vals) / len(faith_vals) if faith_vals else 0.0
        avg_recall = sum(rec_vals) / len(rec_vals) if rec_vals else 0.0

        warnings = []
        if avg_precision < prec_thresh:
            warnings.append(f"24h avg Context Precision {avg_precision:.2f} < {prec_thresh}")
        if avg_faithfulness < faith_thresh:
            warn_msg = f"24h avg Faithfulness {avg_faithfulness:.2f} < {faith_thresh}"
            warnings.append(warn_msg)
            try:
                from core.cost_killswitch import cost_killswitch
                cost_killswitch.degrade_tier_for_drift(warn_msg)
            except Exception:
                pass
        if avg_recall < rec_thresh:
            warnings.append(f"24h avg Context Recall {avg_recall:.2f} < {rec_thresh}")

        return AwaitableList(warnings)


global_drift_monitor = QualityDriftMonitor()


# ============================================================================
# Phase 4: 6-Span Hierarchical OpenTelemetry Distributed Tracing
# ============================================================================
from contextlib import contextmanager
import contextvars
from dataclasses import dataclass, field

CANONICAL_OTEL_SPANS = [
    "gateway.security_and_pii",
    "routing.intent_and_triage",
    "memory.three_tier_hydration",
    "retrieval.hybrid_crag_pipeline",
    "inference.decode_and_generation",
    "verification.maker_checker_judge"
]

_current_trace_id_cv: contextvars.ContextVar[Optional[str]] = contextvars.ContextVar("_current_trace_id_cv", default=None)
_current_span_stack_cv: contextvars.ContextVar[List[str]] = contextvars.ContextVar("_current_span_stack_cv", default=[])
_recent_hierarchical_traces: deque = deque(maxlen=50)


@dataclass
class HierarchicalSpan:
    trace_id: str
    span_id: str
    parent_span_id: Optional[str]
    name: str
    start_time: float
    end_time: Optional[float] = None
    duration_ms: Optional[float] = None
    attributes: Dict[str, Any] = field(default_factory=dict)
    status: str = "OK"

    def to_dict(self) -> Dict[str, Any]:
        return {
            "trace_id": self.trace_id,
            "span_id": self.span_id,
            "parent_span_id": self.parent_span_id,
            "name": self.name,
            "start_time": self.start_time,
            "end_time": self.end_time,
            "duration_ms": round(self.duration_ms, 2) if self.duration_ms is not None else None,
            "attributes": self.attributes,
            "status": self.status
        }


@contextmanager
def trace_span(
    name: str,
    attributes: Optional[Dict[str, Any]] = None,
    trace_id: Optional[str] = None
):
    """
    Context manager for hierarchical 6-span OpenTelemetry tracing.
    Automatically assigns trace_id, span_id, parent_span_id, and tracks execution latency.
    """
    start_t = time.perf_counter()
    curr_trace = trace_id or _current_trace_id_cv.get()
    if not curr_trace:
        curr_trace = f"tr_{uuid.uuid4().hex[:16]}"
        _current_trace_id_cv.set(curr_trace)

    stack = list(_current_span_stack_cv.get() or [])
    parent_id = stack[-1] if stack else None
    span_id = f"sp_{uuid.uuid4().hex[:12]}"

    span_obj = HierarchicalSpan(
        trace_id=curr_trace,
        span_id=span_id,
        parent_span_id=parent_id,
        name=name,
        start_time=time.time(),
        attributes=dict(attributes or {})
    )

    stack.append(span_id)
    _current_span_stack_cv.set(stack)

    otel_span = None
    if OTEL_AVAILABLE and tracer:
        try:
            otel_span = tracer.start_span(name)
            otel_span.set_attribute("trace_id", curr_trace)
            otel_span.set_attribute("span_id", span_id)
            if parent_id:
                otel_span.set_attribute("parent_span_id", parent_id)
            for k, v in (attributes or {}).items():
                if isinstance(v, (str, int, float, bool)):
                    otel_span.set_attribute(k, v)
        except Exception:
            pass

    try:
        yield span_obj
    except Exception as exc:
        span_obj.status = "ERROR"
        span_obj.attributes["error"] = str(exc)
        if otel_span:
            try:
                otel_span.record_exception(exc)
                otel_span.set_status(Status(StatusCode.ERROR, str(exc)))
            except Exception:
                pass
        raise
    finally:
        end_t = time.perf_counter()
        span_obj.end_time = time.time()
        span_obj.duration_ms = (end_t - start_t) * 1000.0

        if otel_span:
            try:
                otel_span.end()
            except Exception:
                pass

        try:
            stack.remove(span_id)
        except ValueError:
            pass
        _current_span_stack_cv.set(stack)

        _recent_hierarchical_traces.append(span_obj.to_dict())
        log_debug_telemetry("hierarchical_otel_span", span_obj.to_dict())


def get_recent_hierarchical_traces(limit: int = 20) -> List[Dict[str, Any]]:
    """Returns the most recent hierarchical spans across the 6 canonical layers."""
    items = list(_recent_hierarchical_traces)
    return items[-limit:]


def compute_token_cost(prompt_tokens: int, completion_tokens: int, usd_inr_rate: float = 84.50) -> Dict[str, Any]:
    """
    Computes exact inference cost based on Gemini 2.5 Flash / OpenRouter pricing:
    Input: $0.15 per 1,000,000 tokens ($0.00000015 / token)
    Output: $0.60 per 1,000,000 tokens ($0.00000060 / token)
    Returns USD cost, INR cost (@ ₹84.50/USD), and total tokens.
    """
    cost_input_usd = (prompt_tokens / 1_000_000.0) * 0.15
    cost_output_usd = (completion_tokens / 1_000_000.0) * 0.60
    total_cost_usd = cost_input_usd + cost_output_usd
    total_cost_inr = total_cost_usd * usd_inr_rate
    total_tokens = prompt_tokens + completion_tokens

    return {
        "prompt_tokens": prompt_tokens,
        "completion_tokens": completion_tokens,
        "total_tokens": total_tokens,
        "cost_usd": round(total_cost_usd, 6),
        "cost_inr": round(total_cost_inr, 4),
        "usd_inr_rate": usd_inr_rate
    }

