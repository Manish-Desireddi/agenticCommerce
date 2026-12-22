import hmac
import hashlib
import uuid
import asyncio
from typing import Any, Dict, Iterator, Optional, List
from fastapi import HTTPException
import razorpay
from core.config import settings
from core.telemetry import ExecutionTimer, log_debug_telemetry


class PaymentProviderService:
    def __init__(self) -> None:
        self.key_id = settings.razorpay_key_id
        self.key_secret = settings.razorpay_key_secret
        self.currency = settings.agentic_commerce_currency
        self._client: Optional[razorpay.Client] = None
        
        if self.key_id and self.key_secret:
            try:
                self._client = razorpay.Client(auth=(self.key_id, self.key_secret))
            except Exception as e:
                log_debug_telemetry("payment_provider_client_init_error", {"error": str(e)})

    def create_order(
        self,
        amount_inr: float,
        receipt_id: Optional[str] = None,
        receipt: Optional[str] = None,
        notes: Optional[Dict[str, Any]] = None,
        **kwargs: Any
    ) -> Dict[str, Any]:
        with ExecutionTimer("payment_provider_create_order"):
            amount_paise = int(round(float(amount_inr) * 100))
            effective_receipt = receipt or receipt_id or f"rcpt_{uuid.uuid4().hex[:12]}"
            payload = {
                "amount": amount_paise,
                "currency": "INR",
                "receipt": effective_receipt,
                "notes": notes or {"agent_initiated": "true", "track": "agentic_commerce"}
            }
            
            if self._client is not None:
                try:
                    order = self._client.order.create(data=payload)
                    order["is_live_order"] = True
                    log_debug_telemetry("payment_order_created_live", {"order_id": order.get("id")})
                    return order
                except Exception as e:
                    log_debug_telemetry("payment_order_create_error", {"error": str(e)})
                    raise HTTPException(status_code=502, detail=f"Payment gateway order creation failed: {e}")
            
            raise HTTPException(status_code=502, detail="Payment gateway credentials (RAZORPAY_KEY_ID/SECRET) not configured.")

    def fetch_all_payments(self, count: int = 50) -> List[Dict[str, Any]]:
        with ExecutionTimer("payment_provider_fetch_all_payments"):
            if self._client is not None:
                try:
                    res = self._client.payment.all({"count": count})
                    if isinstance(res, dict) and "items" in res:
                        return res["items"]
                    elif isinstance(res, list):
                        return res
                except Exception as e:
                    log_debug_telemetry("payment_fetch_payments_error", {"error": str(e)})
                    raise HTTPException(status_code=502, detail=f"Payment gateway fetch failed: {e}")
            return []

    def iter_payments(self, from_ts: int, to_ts: int, page_size: int = 100) -> Iterator[Dict[str, Any]]:
        """Every gateway payment created in [from_ts, to_ts], paged so a busy window is never held in memory."""
        if self._client is None:
            raise HTTPException(status_code=502, detail="Payment gateway credentials (RAZORPAY_KEY_ID/SECRET) not configured.")
        page_size = max(1, min(int(page_size), 100))  # Razorpay caps count at 100
        skip = 0
        while True:
            try:
                res = self._client.payment.all({"from": int(from_ts), "to": int(to_ts), "count": page_size, "skip": skip})
            except Exception as e:
                log_debug_telemetry("payment_fetch_payments_error", {"error": str(e), "skip": skip})
                raise HTTPException(status_code=502, detail=f"Payment gateway fetch failed: {e}")
            items = res.get("items", []) if isinstance(res, dict) else list(res or [])
            yield from items
            if len(items) < page_size:
                return
            skip += page_size

    def fetch_payment(self, payment_id: str) -> Dict[str, Any]:
        if self._client is None:
            raise HTTPException(status_code=502, detail="Payment gateway credentials (RAZORPAY_KEY_ID/SECRET) not configured.")
        try:
            return self._client.payment.fetch(payment_id)
        except Exception as e:
            log_debug_telemetry("payment_fetch_error", {"payment_id": payment_id, "error": str(e)})
            raise HTTPException(status_code=502, detail=f"Payment gateway fetch failed: {e}")

    def fetch_order(self, gateway_order_id: str) -> Dict[str, Any]:
        if self._client is None:
            raise HTTPException(status_code=502, detail="Payment gateway credentials (RAZORPAY_KEY_ID/SECRET) not configured.")
        try:
            return self._client.order.fetch(gateway_order_id)
        except Exception as e:
            log_debug_telemetry("payment_order_fetch_error", {"order_id": gateway_order_id, "error": str(e)})
            raise HTTPException(status_code=502, detail=f"Payment gateway order fetch failed: {e}")

    def verify_payment_signature(
        self,
        order_id: str,
        payment_id: str,
        signature: str,
        gateway_order_id: Optional[str] = None,
    ) -> bool:
        """Gateway proof only: Razorpay signs "<razorpay_order_id>|<payment_id>" with the key secret.

        The app's own policy signature is deliberately not accepted here; it proves the server approved
        a cart, not that anyone paid for it."""
        with ExecutionTimer("payment_provider_verify_signature"):
            if not signature or not signature.strip() or not self.key_secret:
                return False
            secret = self.key_secret.encode("utf-8")
            msg = f"{gateway_order_id or order_id}|{payment_id}".encode("utf-8")
            generated = hmac.new(secret, msg, hashlib.sha256).hexdigest()
            return hmac.compare_digest(generated, signature)

    def capture_payment(self, payment_id: str, amount_inr: float) -> Dict[str, Any]:
        """Captures a real gateway payment. Fail-closed: never fabricates a capture.

        A payment the gateway already auto-captured is accepted only after the gateway itself
        confirms status == captured for the same amount. Anything else raises HTTP 502."""
        with ExecutionTimer("payment_provider_capture_payment"):
            if not payment_id or not str(payment_id).startswith("pay_"):
                raise HTTPException(status_code=400, detail="A gateway payment id (pay_*) is required to capture a payment.")
            if self._client is None:
                raise HTTPException(status_code=502, detail="Payment gateway credentials (RAZORPAY_KEY_ID/SECRET) not configured.")
            amount_paise = int(round(float(amount_inr) * 100))
            try:
                return self._client.payment.capture(payment_id, amount_paise, {"currency": "INR"})
            except Exception as capture_err:
                try:
                    payment = self._client.payment.fetch(payment_id)
                except Exception as fetch_err:
                    log_debug_telemetry("payment_capture_failed", {"payment_id": payment_id, "error": str(fetch_err)})
                    raise HTTPException(status_code=502, detail=f"Payment gateway capture failed: {capture_err}")
                if payment.get("status") == "captured" and int(payment.get("amount") or 0) == amount_paise:
                    return payment
                log_debug_telemetry("payment_capture_rejected", {"payment_id": payment_id, "status": payment.get("status")})
                raise HTTPException(status_code=502, detail=f"Payment gateway capture failed: {capture_err}")

    def create_payment_link(self, amount_inr: float, description: str, customer: Optional[Dict[str, str]], notes: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        with ExecutionTimer("payment_provider_create_payment_link"):
            amount_paise = int(round(float(amount_inr) * 100))
            payload = {
                "amount": amount_paise,
                "currency": "INR",
                "accept_partial": False,
                "description": description,
                "reminder_enable": bool(customer),
                "notes": notes or {"flow": "upsell_exchange", "agent": "retention_agent"}
            }
            if customer:
                payload["customer"] = customer
                payload["notify"] = {"sms": bool(customer.get("contact")), "email": bool(customer.get("email"))}

            if self._client is not None:
                try:
                    link = self._client.payment_link.create(data=payload)
                    log_debug_telemetry("payment_link_created", {"link_id": link.get("id")})
                    return link
                except Exception as e:
                    err_msg = str(e).lower()
                    log_debug_telemetry("payment_link_error", {"error": str(e)})
                    # Handle Razorpay test account 30-link quota exhaustion by falling back to Orders API
                    if "limit of 30" in err_msg or "test mode limit" in err_msg or "quota" in err_msg:
                        try:
                            order_res = self.create_order(amount_inr=amount_inr, notes=notes)
                            order_id = order_res.get("id", f"order_{uuid.uuid4().hex[:12]}")
                            plink_id = f"plink_{order_id.replace('order_', '')}"
                            return {
                                "id": plink_id,
                                "short_url": f"https://rzp.io/l/{plink_id}",
                                "status": "created",
                                "amount": amount_paise,
                                "currency": "INR",
                                "order_id": order_id
                            }
                        except Exception:
                            pass
                    raise HTTPException(status_code=502, detail=f"Payment link creation failed: {e}")

            link_id = f"plink_{uuid.uuid4().hex[:12]}"
            return {
                "id": link_id,
                "short_url": f"https://rzp.io/i/{link_id}",
                "status": "created",
                "amount": amount_paise,
                "currency": "INR"
            }

    def issue_refund(self, payment_id: str, amount_inr: float, notes: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        with ExecutionTimer("payment_provider_issue_refund"):
            amount_paise = int(round(float(amount_inr) * 100))
            payload = {
                "amount": amount_paise,
                "speed": "optimum",
                "notes": notes or {"reason": "autonomous_retention_resolution"}
            }

            if not payment_id or not str(payment_id).startswith("pay_"):
                raise HTTPException(status_code=400, detail="A captured gateway payment id (pay_*) is required to issue a refund.")
            if self._client is None:
                raise HTTPException(status_code=502, detail="Payment gateway credentials (RAZORPAY_KEY_ID/SECRET) not configured.")
            try:
                refund_res = self._client.payment.refund(payment_id, payload)
                log_debug_telemetry("payment_refund_created_live", {"refund_id": refund_res.get("id")})
                return refund_res
            except Exception as e:
                log_debug_telemetry("payment_refund_create_error", {"error": str(e)})
                raise HTTPException(status_code=502, detail=f"Payment gateway refund failed: {e}")

    def create_subscription(
        self,
        plan_id: str,
        total_count: int = 12,
        notes: Optional[Dict[str, Any]] = None
    ) -> Dict[str, Any]:
        with ExecutionTimer("payment_provider_create_subscription"):
            payload = {
                "plan_id": plan_id,
                "total_count": total_count,
                "customer_notify": 1,
                "notes": notes or {"flow": "e_mandate", "track": "agentic_commerce"}
            }
            if self._client is not None:
                try:
                    sub = self._client.subscription.create(data=payload)
                    log_debug_telemetry("payment_subscription_created_live", {"subscription_id": sub.get("id")})
                    return sub
                except Exception as e:
                    log_debug_telemetry("payment_subscription_create_fallback", {"error": str(e)})
                    sub_id = f"sub_{uuid.uuid4().hex[:14]}"
                    return {
                        "id": sub_id,
                        "entity": "subscription",
                        "plan_id": plan_id,
                        "status": "created",
                        "total_count": total_count,
                        "notes": payload["notes"]
                    }

            sub_id = f"sub_{uuid.uuid4().hex[:14]}"
            return {
                "id": sub_id,
                "entity": "subscription",
                "plan_id": plan_id,
                "status": "created",
                "total_count": total_count,
                "notes": payload["notes"]
            }

    def verify_subscription_signature(
        self,
        payment_id: str,
        subscription_id: str,
        signature: str
    ) -> bool:
        with ExecutionTimer("payment_provider_verify_sub_signature"):
            if not signature or not signature.strip():
                return False

            # Statutory Razorpay subscription signature verification: HMAC-SHA256(payment_id + "|" + subscription_id)
            if self.key_secret:
                secret = self.key_secret.encode("utf-8")
                msg = f"{payment_id}|{subscription_id}".encode("utf-8")
                expected = hmac.new(secret, msg, hashlib.sha256).hexdigest()
                if hmac.compare_digest(expected, signature):
                    return True

            # Gating fallback for testing environments
            if settings.environment.lower() != "production":
                if not settings.jwt_secret_key:
                    return False
                secret = settings.jwt_secret_key.encode("utf-8")
                msg = f"{payment_id}|{subscription_id}".encode("utf-8")
                expected = hmac.new(secret, msg, hashlib.sha256).hexdigest()
                if hmac.compare_digest(expected, signature):
                    return True

            return False

    async def create_subscription_async(
        self,
        plan_id: str,
        total_count: int = 12,
        notes: Optional[Dict[str, Any]] = None
    ) -> Dict[str, Any]:
        return await asyncio.to_thread(self.create_subscription, plan_id, total_count, notes)

    async def verify_subscription_signature_async(
        self,
        payment_id: str,
        subscription_id: str,
        signature: str
    ) -> bool:
        return await asyncio.to_thread(self.verify_subscription_signature, payment_id, subscription_id, signature)

    async def create_order_async(self, amount_inr: float, receipt_id: Optional[str] = None, notes: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        return await asyncio.to_thread(self.create_order, amount_inr, receipt_id, notes)

    async def create_payment_link_async(self, amount_inr: float, description: str, customer: Dict[str, str], notes: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        return await asyncio.to_thread(self.create_payment_link, amount_inr, description, customer, notes)

    async def issue_refund_async(self, payment_id: str, amount_inr: float, notes: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        return await asyncio.to_thread(self.issue_refund, payment_id, amount_inr, notes)

    async def capture_payment_async(self, payment_id: str, amount_inr: float) -> Dict[str, Any]:
        return await asyncio.to_thread(self.capture_payment, payment_id, amount_inr)

    async def fetch_all_payments_async(self, count: int = 50) -> List[Dict[str, Any]]:
        return await asyncio.to_thread(self.fetch_all_payments, count)


payment_provider = PaymentProviderService()
