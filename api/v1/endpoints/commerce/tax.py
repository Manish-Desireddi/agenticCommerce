"""Commerce API: tax."""
from typing import Any, Dict, List, Optional
from fastapi import APIRouter, Depends
from services.tax_engine import tax_engine
from core.security import (
    validate_api_key,
    get_verified_caller,
    AuthenticatedIdentity,
)

from .schemas import InvoiceRequest, TaxBreakdownRequest, TaxCalculationRequest

router = APIRouter()


@router.post("/tax/calculate", summary="Autonomous Indian GST & Agentic Commerce MDR Calculation")
async def calculate_tax(
    req: TaxCalculationRequest,
    api_key: str = Depends(validate_api_key)
):
    return tax_engine.calculate_invoice_breakdown(
        base_amount_inr=req.base_amount_inr,
        category=req.category,
        is_inter_state=req.is_inter_state
    )


def _compute_tax_breakdown(
    items: Optional[List[Dict[str, Any]]] = None,
    base_amount_inr: Optional[float] = None,
    amount_inr: Optional[float] = None,
    category: Optional[str] = "Tech Accessories",
    buyer_state: Optional[str] = "KA",
    seller_state: Optional[str] = "KA",
    tax_inclusive: bool = True
) -> Dict[str, Any]:
    effective_amount = 0.0
    if items:
        for it in items:
            p = float(it.get("price_inr", it.get("price", 0.0)) or 0.0)
            q = int(it.get("quantity", 1) or 1)
            effective_amount += p * q
    if effective_amount <= 0.0:
        effective_amount = float(amount_inr or base_amount_inr or 0.0)
    
    cat = category or "Tech Accessories"
    return tax_engine.calculate_invoice_breakdown(
        base_amount_inr=effective_amount,
        category=cat,
        buyer_state=buyer_state or "KA",
        seller_state=seller_state or "KA",
        tax_inclusive=tax_inclusive
    )


@router.post("/tax/breakdown", summary="Calculate Real-Time GST Tax Breakdown")
async def post_tax_breakdown(req: TaxBreakdownRequest):
    return _compute_tax_breakdown(
        items=req.items,
        base_amount_inr=req.base_amount_inr,
        amount_inr=req.amount_inr,
        category=req.category,
        buyer_state=req.buyer_state,
        seller_state=req.seller_state,
        tax_inclusive=bool(req.tax_inclusive if req.tax_inclusive is not None else True)
    )


@router.get("/tax/breakdown", summary="Get Statutory Tax Breakdown for Amount")
async def get_tax_breakdown(
    amount: float = 0.0,
    category: str = "Tech Accessories",
    buyer_state: str = "KA",
    seller_state: str = "KA"
):
    return _compute_tax_breakdown(
        base_amount_inr=amount,
        category=category,
        buyer_state=buyer_state,
        seller_state=seller_state
    )


@router.post("/cart/tax-breakdown", summary="Calculate Cart GST Tax Breakdown")
async def post_cart_tax_breakdown(req: TaxBreakdownRequest):
    return _compute_tax_breakdown(
        items=req.items,
        base_amount_inr=req.base_amount_inr,
        amount_inr=req.amount_inr,
        category=req.category,
        buyer_state=req.buyer_state,
        seller_state=req.seller_state,
        tax_inclusive=bool(req.tax_inclusive if req.tax_inclusive is not None else True)
    )


@router.post("/invoice", summary="Generate Statutory GST Invoice Breakdown")
async def generate_invoice(
    req: InvoiceRequest,
    caller: AuthenticatedIdentity = Depends(get_verified_caller)
) -> Dict[str, Any]:
    breakdown = tax_engine.calculate_invoice_breakdown(
        base_amount_inr=req.base_amount_inr,
        category=req.category or "Tech Accessories",
        order_id=req.order_id,
        buyer_state=req.buyer_state or "KA",
        seller_state=req.seller_state or "KA"
    )
    breakdown["customer_email"] = caller.email
    return breakdown
