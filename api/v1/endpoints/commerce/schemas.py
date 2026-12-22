"""Commerce API: schemas."""
from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field


class CommerceChatRequest(BaseModel):
    query: str = Field(..., description="Customer natural language shopping query")
    action: str = Field(default="assist", description="'assist' for lookup & recommendation or 'checkout' for direct cart gating")
    session_id: Optional[str] = Field(default=None, description="Client multi-turn session ID")
    seen_product_ids: Optional[List[str]] = Field(default=None, description="Product IDs visible in active workbench feed")
    prior_turns: Optional[List[Dict[str, Any]]] = Field(default=None, description="Prior conversation context")
    conversation_history: Optional[List[Dict[str, Any]]] = Field(default=None, description="Recent 4 conversation turns with query, synthesis, and product_ids")


class DirectCheckoutRequest(BaseModel):
    product_id: str = Field(..., description="Product identifier from catalog")
    user_intent: str = Field(..., description="Explanation of user purchase intent")
    quantity: int = Field(default=1, ge=1, le=100, description="Strict positive integer quantity")
    idempotency_key: Optional[str] = None
    negotiation_lease_id: Optional[str] = None


class PaymentVerifyRequest(BaseModel):
    audit_id: str
    order_id: str
    payment_id: str
    # Gateway (Razorpay) signature; absent when store credit covered the whole order.
    signature: Optional[str] = None
    # Server policy signature issued by create-order, binds order, amount, credit, gateway order, product, qty, user.
    gating_signature: Optional[str] = None
    credit_applied_inr: float = 0.0
    # Razorpay signs "<razorpay_order_id>|<payment_id>"; the app's own order_id is not what the gateway signed.
    razorpay_order_id: Optional[str] = None
    amount_inr: float
    product_id: Optional[str] = None
    lock_id: Optional[str] = None
    apply_store_credit: Optional[bool] = False
    quantity: Optional[int] = 1
    negotiation_lease_id: Optional[str] = None
    step_up_verified: Optional[bool] = False
    hitl_confirmed: Optional[bool] = False
    step_up_pin: Optional[str] = None
    step_up_token: Optional[str] = None


class RefundRequest(BaseModel):
    order_id: str
    amount_inr: float
    reason: str
    adjudication_audit_id: Optional[str] = None


class TaxCalculationRequest(BaseModel):
    base_amount_inr: float
    category: str = "Tech Accessories"
    is_inter_state: bool = False


class TaxBreakdownRequest(BaseModel):
    items: Optional[List[Dict[str, Any]]] = None
    base_amount_inr: Optional[float] = None
    amount_inr: Optional[float] = None
    category: Optional[str] = "Tech Accessories"
    buyer_state: Optional[str] = "KA"
    seller_state: Optional[str] = "KA"
    tax_inclusive: Optional[bool] = True


class CreateOrderRequest(BaseModel):
    product_id: Optional[str] = None
    amount_inr: Optional[float] = Field(default=None, gt=0, description="Client price estimate, must be strictly positive if provided")
    user_intent: Optional[str] = "Autonomous Instant Purchase"
    quantity: int = Field(default=1, ge=1, le=100, description="Strict positive integer quantity")
    negotiation_lease_id: Optional[str] = None
    apply_store_credit: Optional[bool] = False
    step_up_verified: Optional[bool] = False
    hitl_confirmed: Optional[bool] = False
    step_up_pin: Optional[str] = None
    items: Optional[List[Dict[str, Any]]] = None
    step_up_token: Optional[str] = None


class InvoiceRequest(BaseModel):
    order_id: str
    base_amount_inr: float
    category: Optional[str] = "Tech Accessories"
    buyer_state: Optional[str] = "KA"
    seller_state: Optional[str] = "KA"


class GatedTransactionAction(BaseModel):
    transaction_id: str
    action: str = Field(..., description="'APPROVE' or 'REJECT'")
    reason: str = Field(..., description="Reason for the decision")


class NegotiateRequest(BaseModel):
    product_id: str = Field(..., description="Target catalog product ID")
    unit_offer: Optional[float] = Field(None, gt=0, description="Proposed unit offer amount in INR")
    offer: Optional[str] = Field(None, description="Legacy string offer for backwards compatibility")
    quantity: int = Field(default=1, ge=1, description="Requested purchase units")
    round: Optional[int] = Field(default=1, ge=1, le=5, description="Ignored; the server derives the round from its attempt counter. Kept for client compatibility.")
    buyer_message: Optional[str] = Field(None, description="Conversational buyer context and requirements")
    session_id: Optional[str] = Field(None, description="Optional active session ID")


class ProductCostItem(BaseModel):
    product_id: str = Field(min_length=1, max_length=64)
    cost_inr: float = Field(gt=0)


class ProductCostLoadRequest(BaseModel):
    costs: List[ProductCostItem] = Field(min_length=1, max_length=500)


class SagaRollbackRequest(BaseModel):
    transaction_id: Optional[str] = None
    saga_id: Optional[str] = None
    order_id: Optional[str] = None
    reason: Optional[str] = "Manual operator intervention via Merchant Governance Console"


class CreateMandateRequest(BaseModel):
    product_id: str
    frequency_days: int = Field(default=30, ge=1, le=365)
    quantity: int = Field(default=1, ge=1, le=100)
    discount_pct: float = Field(default=10.0, ge=0.0, le=50.0)
    razorpay_token_id: Optional[str] = None
    max_amount_inr: Optional[float] = None
    base_amount_inr: Optional[float] = None
    unit_price_inr: Optional[float] = None
    product_title: Optional[str] = None
    category: Optional[str] = None


class VerifyMandateRequest(BaseModel):
    mandate_id: str
    razorpay_payment_id: str
    razorpay_subscription_id: str
    razorpay_signature: str
    razorpay_token_id: Optional[str] = None


class GenerateOtpRequest(BaseModel):
    order_ref: Optional[str] = None


class VerifyOtpRequest(BaseModel):
    order_ref: Optional[str] = None
    otp: str


class BatchMandateRequest(BaseModel):
    product_id: Optional[str] = None
    amount: Optional[float] = None
    original_price: Optional[float] = None
    discount_pct: Optional[float] = 10.0
    frequency: str = "monthly"


class AnalyticsEventRequest(BaseModel):
    event: str = Field(..., description="Telemetry event identifier")
    properties: Dict[str, Any] = Field(default_factory=dict, description="Sanitized event properties")
