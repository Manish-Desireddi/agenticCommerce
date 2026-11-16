import json
import time
from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field
from retrieval.chroma_store import chroma_catalog_store
from services.transaction_gating import transaction_gating
from services.payment_provider import payment_provider
from core.telemetry import ExecutionTimer, log_debug_telemetry
from core.redis_client import get_sync_redis_client
from database.models import SessionLocal, OrderRecord


class AutonomousCheckoutTool:
    def __init__(self) -> None:
        self.catalog_store = chroma_catalog_store

    def search_and_recommend(self, query: str, top_k: int = 12) -> Dict[str, Any]:
        with ExecutionTimer("tool_search_and_recommend"):
            items = chroma_catalog_store.query_inventory(query=query, top_k=top_k)
            return {
                "query": query,
                "matches": items,
                "count": len(items)
            }

    def execute_bounded_checkout(
        self,
        product_id: str,
        user_intent: str,
        customer_email: Optional[str] = None,
        customer_phone: Optional[str] = None,
        session_id: Optional[str] = None,
        user_id: Optional[str] = None
    ) -> Dict[str, Any]:
        with ExecutionTimer("tool_execute_bounded_checkout"):
            if os.getenv("ENVIRONMENT") == "production" and (not user_id or user_id in ("shopper", "guest", "anonymous_shopper")):
                return {
                    "status": "failed",
                    "error": "Authentication required: authenticated identity mandatory for checkout in production."
                }

            resolved_user_id = user_id or session_id or "shopper"
            resolved_email = customer_email or (f"{resolved_user_id}@agentic.commerce" if user_id else "guest@agentic.commerce")

            product = chroma_catalog_store.get_product_by_id(product_id)
            if not product:
                return {
                    "status": "failed",
                    "error": f"Product '{product_id}' not found in inventory catalog."
                }
            
            amount_inr = float(product["price_inr"])
            original_amount_inr = amount_inr
            is_negotiated = False

            # Check for Redis-backed active negotiated counter-offer
            redis = get_sync_redis_client()
            if redis:
                try:
                    keys = []
                    if resolved_user_id:
                        keys.append(f"nego:{resolved_user_id}:{product_id}")
                        keys.append(f"nego:{resolved_user_id}")
                    if session_id:
                        keys.append(f"nego:{session_id}")
                    keys.append(f"nego:{product_id}")
                    for k in keys:
                        raw = redis.get(k)
                        if raw:
                            try:
                                deal = json.loads(raw) if isinstance(raw, str) else raw
                                if deal and deal.get("accepted") and deal.get("proposed_price"):
                                    proposed = float(deal["proposed_price"])
                                    if 0 < proposed < amount_inr:
                                        amount_inr = round(proposed, 2)
                                        is_negotiated = True
                                        break
                            except Exception:
                                pass
                except Exception as e:
                    log_debug_telemetry("redis_nego_read_error", {"error": str(e)})
            
            # Step 1: Evaluate Transaction Gating Policies
            gate_result = transaction_gating.evaluate_checkout_intent(
                amount_inr=amount_inr,
                product_id=product_id,
                user_intent=user_intent
            )
            
            if not gate_result["approved"]:
                return {
                    "status": "blocked",
                    "reason": gate_result["reason"],
                    "audit_id": str(gate_result["audit_id"])[:250],
                    "product": product
                }
            
            # Step 2: Create Gateway Order
            import uuid
            from datetime import datetime, timezone
            order_id = f"ORD-{datetime.now(timezone.utc).strftime('%Y%m%d')}-{uuid.uuid4().hex[:6].upper()}"
            rz_order_id = None
            notes = {"order_id": order_id, "product_id": str(product_id), "user_id": resolved_user_id}
            if payment_provider._client is not None:
                try:
                    order_obj = payment_provider.create_order(
                        amount_inr=amount_inr,
                        receipt=order_id,
                        notes=notes
                    )
                    rz_order_id = order_obj.get("razorpay_order_id") or order_obj.get("id")
                except Exception as ex:
                    log_debug_telemetry("tool_create_order_warning", {"error": str(ex)})

            # Step 3: Persist OrderRecord in PostgreSQL
            try:
                with SessionLocal() as db:
                    new_order = OrderRecord(
                        order_id=order_id,
                        user_id=resolved_user_id,
                        customer_email=resolved_email,
                        product_id=str(product_id),
                        amount_inr=amount_inr,
                        total_amount_inr=amount_inr,
                        list_price_inr=original_amount_inr,
                        status="INITIATED",
                        delivery_status="PENDING",
                        resolution_status="PENDING",
                        razorpay_payment_id=rz_order_id
                    )
                    db.add(new_order)
                    db.commit()
            except Exception as db_err:
                log_debug_telemetry("tool_order_persist_error", {"error": str(db_err)})
                if os.getenv("ENVIRONMENT") == "production":
                    return {
                        "status": "failed",
                        "error": f"Database transaction failed: could not persist order {order_id}"
                    }

            return {
                "checkout_status": "APPROVED_AND_READY",
                "order_id": order_id,
                "razorpay_order_id": rz_order_id,
                "razorpay_key_id": payment_provider.key_id,
                "amount_inr": amount_inr,
                "amount_paise": int(round(amount_inr * 100)),
                "original_amount_inr": original_amount_inr,
                "is_negotiated": is_negotiated,
                "title": product["title"],
                "product_id": str(product_id),
                "audit_id": str(gate_result["audit_id"])[:250],
                "product": product,
                "gating_verification": gate_result["entry"]
            }


checkout_tool = AutonomousCheckoutTool()
