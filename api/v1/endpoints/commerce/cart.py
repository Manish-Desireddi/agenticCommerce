"""Commerce API: cart."""
from fastapi import APIRouter, Depends
from services.cart_service import cart_service, CartItem
from core.security import (
    get_verified_caller,
    AuthenticatedIdentity,
)


router = APIRouter()


@router.post("/cart/add", summary="Add Item to Session Shopping Cart")
async def add_to_cart(
    session_id: str,
    item: CartItem,
    caller: AuthenticatedIdentity = Depends(get_verified_caller)
):
    # Key by verified identity: a client-supplied session_id alone would let any caller read or write another cart.
    return cart_service.add_item(session_id, item, user_id=caller.user_id or caller.sub)


@router.get("/cart", summary="Retrieve Session Shopping Cart")
async def get_cart(
    session_id: str,
    caller: AuthenticatedIdentity = Depends(get_verified_caller)
):
    return cart_service.get_or_create_cart(session_id, user_id=caller.user_id or caller.sub)
