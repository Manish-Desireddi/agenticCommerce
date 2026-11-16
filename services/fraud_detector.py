import collections
import json
import time
from typing import Any, Dict, List, Optional
from core.telemetry import ExecutionTimer, log_debug_telemetry
from core.redis_client import get_sync_redis_client

DISPOSABLE_DOMAINS = {"tempmail.com", "throwaway.email", "guerrillamail.com", "sharklasers.com", "10minutemail.com"}


class SemanticFraudScorer:
    """Calculates multidimensional fraud risk score (0.0 to 1.0) with resilient velocity tracking."""
    def __init__(self) -> None:
        self._memory_velocity: Dict[str, collections.deque] = collections.defaultdict(lambda: collections.deque(maxlen=20))
        self._recorded_orders: collections.deque = collections.deque(maxlen=100)

    def evaluate_risk(
        self,
        customer_email: str,
        customer_phone: Optional[str] = "",
        amount_inr: float = 0.0,
        user_intent: str = "",
        record_attempt: bool = False,
        order_id: Optional[str] = None
    ) -> Dict[str, Any]:
        with ExecutionTimer("fraud_scoring_evaluation"):
            risk_score = 0.0
            reasons = []

            # Check 1: Disposable email domain
            domain = customer_email.split("@")[-1].lower() if "@" in customer_email else ""
            if domain in DISPOSABLE_DOMAINS:
                risk_score += 0.45
                reasons.append(f"High risk disposable email domain: {domain}")

            # Check 2: Transaction velocity spike via local memory first with Redis fallback
            now = time.time()
            recent_txns: List[float] = []
            if customer_email in self._memory_velocity and len(self._memory_velocity[customer_email]) > 0:
                recent_txns = [t for t in self._memory_velocity[customer_email] if (now - t) < 600]
            else:
                try:
                    client = get_sync_redis_client()
                    if client:
                        raw = client.get(f"fraud_vel:{customer_email}")
                        if raw:
                            txns = json.loads(raw)
                            recent_txns = [t for t in txns if (now - t) < 600]
                except Exception as e:
                    log_debug_telemetry("fraud_scorer_redis_read_warning", {"error": str(e)})
                    recent_txns = [t for t in self._memory_velocity[customer_email] if (now - t) < 600]

            # High velocity threshold: requires > 6 distinct attempts in 10 minutes
            if len(recent_txns) >= 6:
                risk_score += 0.25
                reasons.append(f"High velocity: {len(recent_txns)} purchase attempts in 10 minutes")

            # Check 3: Abnormal high-ticket spike (> ₹1,50,000)
            if amount_inr > 150000.0:
                risk_score += 0.10
                reasons.append(f"Elevated ticket value (₹{amount_inr}) triggers secondary factor check")

            # Check 4: Valid phone format (Indian 10-digit / +91)
            # Empty phone numbers are optional on profile and incur 0.0 penalty
            raw_phone = str(customer_phone or "").strip()
            if raw_phone:
                clean_phone = raw_phone.replace("+91", "").replace(" ", "").replace("-", "").strip()
                if not (clean_phone.isdigit() and len(clean_phone) == 10):
                    risk_score += 0.15
                    reasons.append("Invalid or suspicious MSISDN phone format")

            # Check 5: Perishable freshness and spoiled goods verification
            if "spoilt" in user_intent.lower() or "spoil" in user_intent.lower():
                risk_score += 0.20
                reasons.append("Claim for spoiled goods requires freshness timestamp verification")

            # Check 6: Only record attempt on explicit payment/order creation deduplicated by order_id
            if record_attempt:
                if order_id:
                    should_record = order_id not in self._recorded_orders
                    if should_record:
                        self._recorded_orders.append(order_id)
                else:
                    should_record = True
            else:
                should_record = False

            if should_record:
                recent_txns.append(now)
                self._memory_velocity[customer_email].append(now)
                if client:
                    try:
                        client.set(f"fraud_vel:{customer_email}", json.dumps(recent_txns), ex=600)
                    except Exception as e:
                        log_debug_telemetry("fraud_scorer_redis_write_warning", {"error": str(e)})

            is_flagged = risk_score >= 0.70
            log_debug_telemetry("fraud_score_computed", {
                "email": customer_email,
                "score": risk_score,
                "flagged": is_flagged
            })

            return {
                "risk_score": round(min(1.0, risk_score), 2),
                "is_fraud_flagged": is_flagged,
                "reasons": reasons,
                "recommendation": "BLOCK" if is_flagged else "APPROVE"
            }


fraud_scorer = SemanticFraudScorer()
