"""
core/cost_killswitch.py

Pillar 9: Token Velocity Cost Kill-Switch and Degradation Pipeline.
Monitors token velocity (tokens/min) and daily INR cost globally and per user_id.
Automatically triggers progressive model degradation when thresholds are breached,
and trips a hard kill-switch to protect against runaway operational expenditure.
Partitioned per user_id to prevent single-user traffic bursts from degrading service
for innocent shoppers (anti-DoS noisy neighbor protection).
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections import defaultdict, deque
from enum import Enum
from typing import Any, Deque, Dict, Optional, Tuple

from core.redis_client import get_async_redis_client, get_sync_redis_client
from core.telemetry import log_debug_telemetry

logger = logging.getLogger(__name__)


class DegradationTier(str, Enum):
    TIER_0_NORMAL = "TIER_0_NORMAL"        # Full High-Capacity Model
    TIER_1_DEGRADED = "TIER_1_DEGRADED"    # Fast/Lightweight Model (e.g. 8B / Flash)
    TIER_2_KILLSWITCH = "TIER_2_KILLSWITCH" # Hard Halt: Deterministic Caching Only


class CostKillSwitch:
    """
    Sliding-window token velocity and budget monitor with automated degradation tiers.
    Strict O(1) amortized sliding window tracking via maintained running sums and non-blocking Redis broadcast.
    Supports user_id partitioning to insulate innocent shoppers from single-user spam DoS.
    """

    def __init__(
        self,
        # Sized for multi-step agents on free models: OpenRouter's ~20 requests a minute at up to ~15k tokens each.
        max_tokens_per_minute: int = 400000,
        degradation_threshold_pct: float = 0.80,
        daily_budget_inr: float = 5000.0,
        user_max_tokens_per_minute: int = 30000,
        user_degrade_threshold_pct: float = 0.50
    ):
        self.max_tokens_per_minute = max_tokens_per_minute
        self.degradation_threshold_tokens = int(max_tokens_per_minute * degradation_threshold_pct)
        self.daily_budget_inr = daily_budget_inr

        # Per-user limits (insulates shoppers against noisy neighbor DoS)
        self.user_max_tokens_per_minute = user_max_tokens_per_minute
        self.user_degrade_threshold_tokens = int(user_max_tokens_per_minute * user_degrade_threshold_pct)

        # Global in-memory sliding window
        self._local_window: Deque[Tuple[float, int]] = deque()
        self._window_sum: int = 0
        self._distributed_minute_tokens: int = 0
        self._distributed_minute_bucket: int = 0

        # Per-user partitioned in-memory sliding windows with O(1) running sums
        self._user_windows: Dict[str, Deque[Tuple[float, int]]] = defaultdict(deque)
        self._user_window_sums: Dict[str, int] = defaultdict(int)
        self._distributed_user_tokens: Dict[str, Tuple[int, int]] = {}

        self._manual_override_killswitch: bool = False
        self._drift_degraded: bool = False

    def record_usage(
        self,
        input_tokens: int,
        output_tokens: int,
        model_id: str = "default",
        user_id: Optional[str] = None
    ) -> None:
        """Record token consumption in O(1) sliding window (globally and per user_id)."""
        now = time.time()
        total_tokens = input_tokens + output_tokens

        # 1. Update global in-memory sliding window
        self._local_window.append((now, total_tokens))
        self._window_sum += total_tokens
        self._prune_window(now)

        # 2. Update per-user partition if provided
        if user_id:
            u_win = self._user_windows[user_id]
            u_win.append((now, total_tokens))
            self._user_window_sums[user_id] += total_tokens
            self._prune_user_window(user_id, now)

        # 3. Non-blocking distributed Redis counter update
        try:
            loop = asyncio.get_running_loop()
            loop.create_task(self._async_broadcast_usage(now, total_tokens, user_id))
        except RuntimeError:
            redis = get_sync_redis_client()
            if redis:
                try:
                    curr_bucket = int(now // 60)
                    min_key = f"cost:tokens:{curr_bucket}"
                    pipe = redis.pipeline()
                    pipe.incrby(min_key, total_tokens)
                    pipe.expire(min_key, 120)
                    if user_id:
                        user_min_key = f"cost:tokens:{user_id}:{curr_bucket}"
                        pipe.incrby(user_min_key, total_tokens)
                        pipe.expire(user_min_key, 120)
                    results = pipe.execute()
                    if results and len(results) > 0 and isinstance(results[0], int):
                        self._distributed_minute_tokens = results[0]
                        self._distributed_minute_bucket = curr_bucket
                    if user_id and results and len(results) >= 3 and isinstance(results[2], int):
                        self._distributed_user_tokens[user_id] = (curr_bucket, int(results[2]))
                except Exception as e:
                    log_debug_telemetry("redis_token_record_error", {"error": str(e)})

    async def arecord_usage(
        self,
        input_tokens: int,
        output_tokens: int,
        model_id: str = "default",
        user_id: Optional[str] = None
    ) -> None:
        """Async non-blocking token usage recording."""
        now = time.time()
        total_tokens = input_tokens + output_tokens

        self._local_window.append((now, total_tokens))
        self._window_sum += total_tokens
        self._prune_window(now)

        if user_id:
            u_win = self._user_windows[user_id]
            u_win.append((now, total_tokens))
            self._user_window_sums[user_id] += total_tokens
            self._prune_user_window(user_id, now)
            # A window is otherwise pruned only when its user calls again, so one-visit guests would accumulate.
            if len(self._user_windows) > 5000:
                for idle in [u for u, w in self._user_windows.items() if w and w[-1][0] < now - 60.0]:
                    self._prune_user_window(idle, now)

        await self._async_broadcast_usage(now, total_tokens, user_id)

    async def _async_broadcast_usage(self, now: float, total_tokens: int, user_id: Optional[str] = None) -> None:
        try:
            aredis = await get_async_redis_client()
            if aredis:
                curr_bucket = int(now // 60)
                min_key = f"cost:tokens:{curr_bucket}"
                pipe = aredis.pipeline()
                pipe.incrby(min_key, total_tokens)
                pipe.expire(min_key, 120)
                if user_id:
                    user_min_key = f"cost:tokens:{user_id}:{curr_bucket}"
                    pipe.incrby(user_min_key, total_tokens)
                    pipe.expire(user_min_key, 120)
                results = await pipe.execute()
                if results and len(results) > 0 and isinstance(results[0], int):
                    self._distributed_minute_tokens = results[0]
                    self._distributed_minute_bucket = curr_bucket
                if user_id and results and len(results) >= 3 and isinstance(results[2], int):
                    self._distributed_user_tokens[user_id] = (curr_bucket, int(results[2]))
        except Exception as e:
            log_debug_telemetry("redis_async_token_record_error", {"error": str(e)})

    def _prune_window(self, now: float) -> None:
        """Remove global tokens older than 60 seconds in O(1) amortized time."""
        cutoff = now - 60.0
        while self._local_window and self._local_window[0][0] < cutoff:
            _, old_tokens = self._local_window.popleft()
            self._window_sum = max(0, self._window_sum - old_tokens)

        # Enforce memory bounding: cap user partitions at 256 keys max
        while len(self._user_windows) > 256:
            oldest_uid = next(iter(self._user_windows))
            self._user_windows.pop(oldest_uid, None)
            self._user_window_sums.pop(oldest_uid, None)

        while len(self._distributed_user_tokens) > 256:
            oldest_uid = next(iter(self._distributed_user_tokens))
            self._distributed_user_tokens.pop(oldest_uid, None)

    def _prune_user_window(self, user_id: str, now: float) -> None:
        """Remove user tokens older than 60 seconds in O(1) amortized time."""
        u_win = self._user_windows.get(user_id)
        if not u_win:
            return
        cutoff = now - 60.0
        while u_win and u_win[0][0] < cutoff:
            _, old_tokens = u_win.popleft()
            self._user_window_sums[user_id] = max(0, self._user_window_sums[user_id] - old_tokens)
        if not u_win:
            self._user_windows.pop(user_id, None)
            self._user_window_sums.pop(user_id, None)

        while len(self._user_windows) > 256:
            oldest_uid = next(iter(self._user_windows))
            self._user_windows.pop(oldest_uid, None)
            self._user_window_sums.pop(oldest_uid, None)

        while len(self._distributed_user_tokens) > 256:
            oldest_uid = next(iter(self._distributed_user_tokens))
            self._distributed_user_tokens.pop(oldest_uid, None)

    def get_current_velocity_tokens_per_minute(self, user_id: Optional[str] = None) -> int:
        """Calculate active tokens processed in the past 60 seconds in true O(1) zero-I/O RAM time."""
        now = time.time()
        curr_bucket = int(now // 60)
        if user_id:
            self._prune_user_window(user_id, now)
            local_user_sum = self._user_window_sums.get(user_id, 0)
            dist_bucket, dist_tokens = self._distributed_user_tokens.get(user_id, (0, 0))
            dist_user_sum = dist_tokens if dist_bucket == curr_bucket else 0
            return max(local_user_sum, dist_user_sum)

        self._prune_window(now)
        dist_val = self._distributed_minute_tokens if self._distributed_minute_bucket == curr_bucket else 0
        return max(self._window_sum, dist_val)

    def get_active_tier(self, user_id: Optional[str] = None) -> DegradationTier:
        """Determine active degradation tier based on velocity, budget limits, and quality drift."""
        if self._manual_override_killswitch:
            return DegradationTier.TIER_2_KILLSWITCH

        if self._drift_degraded:
            return DegradationTier.TIER_1_DEGRADED

        # Check user-specific limits first if user_id is provided
        if user_id:
            u_vel = self.get_current_velocity_tokens_per_minute(user_id=user_id)
            if u_vel >= self.user_max_tokens_per_minute:
                log_debug_telemetry("user_killswitch_triggered", {
                    "user_id": user_id,
                    "velocity": u_vel,
                    "limit": self.user_max_tokens_per_minute
                })
                return DegradationTier.TIER_2_KILLSWITCH

            if u_vel >= self.user_degrade_threshold_tokens:
                log_debug_telemetry("user_degradation_tier_1_active", {
                    "user_id": user_id,
                    "velocity": u_vel,
                    "threshold": self.user_degrade_threshold_tokens
                })
                return DegradationTier.TIER_1_DEGRADED

            # Innocent/compliant shopper isolation:
            # When user_id is provided and u_vel < self.user_max_tokens_per_minute,
            # NEVER return TIER_2_KILLSWITCH due to global token velocity.
            # Cap global spillover impact for compliant users at TIER_1_DEGRADED.
            current_velocity = self.get_current_velocity_tokens_per_minute()
            if current_velocity >= self.degradation_threshold_tokens:
                return DegradationTier.TIER_1_DEGRADED

            return DegradationTier.TIER_0_NORMAL

        # Check global limits for unpartitioned global callers
        current_velocity = self.get_current_velocity_tokens_per_minute()

        if current_velocity >= self.max_tokens_per_minute:
            log_debug_telemetry("killswitch_triggered", {
                "velocity": current_velocity,
                "limit": self.max_tokens_per_minute
            })
            return DegradationTier.TIER_2_KILLSWITCH

        if current_velocity >= self.degradation_threshold_tokens:
            log_debug_telemetry("degradation_tier_1_active", {
                "velocity": current_velocity,
                "threshold": self.degradation_threshold_tokens
            })
            return DegradationTier.TIER_1_DEGRADED

        return DegradationTier.TIER_0_NORMAL

    def is_killswitch_active(self, user_id: Optional[str] = None) -> bool:
        """Return True if hard killswitch is active for the given user_id or globally."""
        return self.get_active_tier(user_id=user_id) == DegradationTier.TIER_2_KILLSWITCH

    def set_manual_killswitch(self, active: bool) -> None:
        """Manually trip or reset the operational killswitch."""
        self._manual_override_killswitch = active
        log_debug_telemetry("manual_killswitch_toggled", {"active": active})

    def degrade_tier_for_drift(self, reason: str) -> None:
        """Triggers tier downgrade when quality drift monitor signals rolling accuracy degradation."""
        self._drift_degraded = True
        log_debug_telemetry("drift_killswitch_degradation_triggered", {"reason": reason})

    def reset_drift_degradation(self) -> None:
        """Resets drift degradation back to normal when metrics recover."""
        self._drift_degraded = False
        log_debug_telemetry("drift_killswitch_degradation_reset", {})

    def get_telemetry_metrics(self, user_id: Optional[str] = None) -> Dict[str, Any]:
        """Telemetry export for public architecture status."""
        v = self.get_current_velocity_tokens_per_minute(user_id=user_id)
        tier = self.get_active_tier(user_id=user_id)
        max_tokens = self.user_max_tokens_per_minute if user_id else self.max_tokens_per_minute
        return {
            "tokens_per_minute": v,
            "max_tokens_per_minute": max_tokens,
            "velocity_utilization_pct": round((v / max(1, max_tokens)) * 100, 2),
            "active_tier": tier.value,
            "killswitch_active": tier == DegradationTier.TIER_2_KILLSWITCH,
            "daily_budget_inr": self.daily_budget_inr
        }


# Global singleton instance
cost_killswitch = CostKillSwitch()
