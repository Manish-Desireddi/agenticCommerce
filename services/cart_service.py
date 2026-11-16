import collections
import json
import uuid
from typing import Dict, List, Any, Optional
from pydantic import BaseModel, Field
from core.telemetry import log_debug_telemetry
from core.redis_client import get_sync_redis_client


from datetime import datetime, timezone
from database.models import SessionLocal, CartRecord


class CartItem(BaseModel):
    product_id: str
    title: str
    price_inr: float
    quantity: int = 1
    category: str = "General"


class CartState(BaseModel):
    session_id: str
    user_id: Optional[str] = None
    items: List[CartItem] = Field(default_factory=list)
    total_amount_inr: float = 0.0
    discount_inr: float = 0.0
    final_payable_inr: float = 0.0


class AutonomousCartService:
    """Manages multi-item shopping carts, bundle discounts, and aggregated checkout payloads with Redis and Supabase backing."""
    def __init__(self) -> None:
        self._carts: Dict[str, CartState] = {}

    def _cart_key(self, session_id: str, user_id: Optional[str] = None) -> str:
        if user_id and str(user_id).strip():
            return f"cart:{user_id.strip()}"
        return f"cart:{session_id.strip()}"

    def get_or_create_cart(self, session_id: str, user_id: Optional[str] = None) -> CartState:
        key = self._cart_key(session_id, user_id)
        client = get_sync_redis_client()
        if client:
            try:
                raw = client.get(key)
                if raw:
                    data = json.loads(raw)
                    cart = CartState(**data)
                    self._carts[key] = cart
                    return cart
            except Exception as e:
                log_debug_telemetry("cart_redis_fetch_error", {"key": key, "error": str(e)})

        if key not in self._carts:
            self._carts[key] = CartState(session_id=session_id, user_id=user_id)
        return self._carts[key]

    def add_item(self, session_id: str, item: CartItem, user_id: Optional[str] = None) -> CartState:
        key = self._cart_key(session_id, user_id)
        cart = self.get_or_create_cart(session_id, user_id)
        # Check if item exists in cart
        matched = False
        for existing in cart.items:
            if existing.product_id == item.product_id:
                existing.quantity += item.quantity
                matched = True
                break

        if not matched:
            cart.items.append(item)

        if user_id and not cart.user_id:
            cart.user_id = user_id

        self._recalculate(cart)
        self._persist(cart, key)
        log_debug_telemetry("cart_item_added", {"key": key, "product": item.title, "count": len(cart.items)})
        return cart

    def clear_cart(self, session_id: str, user_id: Optional[str] = None) -> None:
        key = self._cart_key(session_id, user_id)
        if key in self._carts:
            del self._carts[key]
        if session_id in self._carts:
            del self._carts[session_id]
        client = get_sync_redis_client()
        if client:
            try:
                client.delete(key)
                if key != f"cart:{session_id}":
                    client.delete(f"cart:{session_id}")
            except Exception as e:
                log_debug_telemetry("cart_redis_fetch_error", {"key": key, "error": str(e)})

    def _persist(self, cart: CartState, key: Optional[str] = None) -> None:
        cart_key = key or self._cart_key(cart.session_id, cart.user_id)
        self._carts[cart_key] = cart
        client = get_sync_redis_client()
        if client:
            try:
                payload = json.dumps(cart.model_dump())
                client.set(cart_key, payload, ex=86400 * 7)
            except Exception as e:
                log_debug_telemetry("cart_redis_fetch_error", {"key": key, "error": str(e)})

        # Best-effort persistence to Supabase CartRecord
        try:
            db = SessionLocal()
            try:
                uid = cart.user_id or cart.session_id
                existing = db.query(CartRecord).filter_by(id=cart_key).first()
                items_data = [i.model_dump() for i in cart.items]
                now = datetime.now(timezone.utc)
                if not existing:
                    db.add(CartRecord(
                        id=cart_key,
                        user_id=uid,
                        items=items_data,
                        created_at=now,
                        updated_at=now
                    ))
                else:
                    existing.items = items_data
                    existing.updated_at = now
                db.commit()
            finally:
                db.close()
        except Exception as e:
            log_debug_telemetry("cart_db_persist_error", {"key": cart_key, "error": str(e)})

    def _recalculate(self, cart: CartState) -> None:
        subtotal = sum(i.price_inr * i.quantity for i in cart.items)
        total_units = sum(i.quantity for i in cart.items)
        max_bundle_discount_inr = 1500.0

        discount = 0.0
        if total_units >= 3 and cart.items:
            # Group units and subtotal by category
            cat_units: Dict[str, int] = collections.defaultdict(int)
            cat_subtotals: Dict[str, float] = collections.defaultdict(float)
            for i in cart.items:
                cat = i.category or "General"
                cat_units[cat] += i.quantity
                cat_subtotals[cat] += i.price_inr * i.quantity

            qualifying_categories = {cat for cat, u in cat_units.items() if u >= 3}
            if qualifying_categories:
                # Apply 10% to qualifying categories where 3+ units are purchased
                qualifying_subtotal = sum(cat_subtotals[cat] for cat in qualifying_categories)
                discount = qualifying_subtotal * 0.10
            else:
                # Multi-item cart across categories: 10% of subtotal, but protected against penny-item gaming
                # Never exceed 35% of the lowest-priced item's line total, and capped at max_bundle_discount_inr
                raw_discount = subtotal * 0.10
                min_item_line_total = min(i.price_inr * i.quantity for i in cart.items)
                penny_protection_cap = min_item_line_total * 0.35
                discount = min(raw_discount, penny_protection_cap)

            discount = min(discount, max_bundle_discount_inr)

        cart.total_amount_inr = round(subtotal, 2)
        cart.discount_inr = round(discount, 2)
        cart.final_payable_inr = round(subtotal - cart.discount_inr, 2)


cart_service = AutonomousCartService()
