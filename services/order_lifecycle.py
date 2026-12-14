"""Order fulfilment clock.

Delivery is simulated, not instant: a paid order moves PROCESSING -> SHIPPED -> OUT_FOR_DELIVERY -> DELIVERED
across settings.demo_delivery_minutes so a shopper can watch it happen and file claims only after arrival.
Status is advanced lazily on read; terminal and resolution states are never overwritten."""
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

from core.config import settings

# (status, fraction of the delivery span at which the order enters it)
_STAGES = (("PROCESSING", 0.0), ("SHIPPED", 0.25), ("OUT_FOR_DELIVERY", 0.6))
IN_FLIGHT = {name for name, _ in _STAGES}


def simulation_allowed() -> bool:
    """Time-travel controls (lifecycle PATCH, claim age override) are the point of a demo; only production hides them."""
    return str(settings.environment).lower() != "production"


def _aware(dt: datetime) -> datetime:
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def expected_status(order_date: datetime, now: Optional[datetime] = None) -> str:
    now = now or datetime.now(timezone.utc)
    span = max(settings.demo_delivery_minutes, 0.01) * 60.0
    progress = (now - _aware(order_date)).total_seconds() / span
    if progress >= 1.0:
        return "DELIVERED"
    stage = _STAGES[0][0]
    for name, start in _STAGES:
        if progress >= start:
            stage = name
    return stage


def advance_order(order: Any, now: Optional[datetime] = None) -> bool:
    """Move an in-flight order forward. Returns True when the row changed and must be committed."""
    current = (getattr(order, "delivery_status", None) or "").upper()
    if current not in IN_FLIGHT or not getattr(order, "order_date", None):
        return False
    now = now or datetime.now(timezone.utc)
    target = expected_status(order.order_date, now)
    if target == current:
        return False
    order.delivery_status = target
    if target == "DELIVERED":
        span = max(settings.demo_delivery_minutes, 0.01) * 60.0
        order.delivered_at = _aware(order.order_date) + timedelta(seconds=span)
    return True
