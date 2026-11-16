'use client';

import { useCallback, useState } from 'react';
import { useCart } from '@/context/CartContext';
import type { Product, CartItem } from '@/types/workbench.types';
import {
  createDirectOrderPayload,
  createCartOrderPayload,
  type OrderDetails,
  type CheckoutOptions,
} from '@/components/OfficialCheckout';

interface UseWorkbenchCartProps {
  fetchAuditData: () => Promise<void>;
  setApiError: (err: { message: string; code: string; details?: string } | null) => void;
}

export function useWorkbenchCart({ fetchAuditData, setApiError }: UseWorkbenchCartProps) {
  const [settlementOrder, setSettlementOrder] = useState<OrderDetails | null>(null);
  const {
    cartItems,
    isCartOpen,
    addToCart: cartAddToCart,
    updateCartQuantity,
    removeFromCart,
    clearCart,
    setIsCartOpen,
    isStoreCreditEnabled,
  } = useCart();

  const addToCart = useCallback(
    (product: Product) => {
      cartAddToCart({
        id: product.id,
        title: product.title,
        price_inr: product.price_inr,
        category: product.category,
        brand: product.brand,
        sku: product.sku,
        quantity: 1,
      });
    },
    [cartAddToCart]
  );

  const removeCartItem = useCallback(
    (productId: string) => {
      removeFromCart(productId);
    },
    [removeFromCart]
  );

  const initiateCheckout = useCallback(
    async (product: Product, options?: CheckoutOptions) => {
      let leaseId = options?.negotiationLeaseId;
      let negPrice = options?.negotiatedPrice;
      if (typeof window !== 'undefined' && (!leaseId || negPrice === undefined)) {
        try {
          const stored = sessionStorage.getItem(`neg_deal_${product.id}`);
          if (stored) {
            const parsed = JSON.parse(stored);
            if (parsed.lease_id || parsed.deal_token) {
              leaseId = leaseId || parsed.lease_id || parsed.deal_token;
              negPrice = negPrice !== undefined ? negPrice : (parsed.negotiated_price || parsed.agreed_price || parsed.price_inr);
            }
          }
        } catch {
          // ignore session storage read errors
        }
      }

      const mergedOptions: CheckoutOptions = {
        ...options,
        negotiationLeaseId: leaseId,
        negotiatedPrice: negPrice,
        applyStoreCredit: options?.applyStoreCredit !== undefined ? options.applyStoreCredit : isStoreCreditEnabled,
      };

      const orderDetails = createDirectOrderPayload(product, mergedOptions.applyStoreCredit ?? false, mergedOptions);
      setSettlementOrder(orderDetails);
    },
    [isStoreCreditEnabled]
  );

  const cartCheckout = useCallback(
    async (applyStoreCredit?: boolean, options?: CheckoutOptions) => {
      if (cartItems.length === 0) return;
      const effectiveStoreCredit = applyStoreCredit !== undefined ? applyStoreCredit : (options?.applyStoreCredit !== undefined ? options.applyStoreCredit : isStoreCreditEnabled);
      const mergedOptions: CheckoutOptions = {
        ...options,
        applyStoreCredit: effectiveStoreCredit,
      };
      const orderDetails = createCartOrderPayload(cartItems, effectiveStoreCredit, mergedOptions);
      setIsCartOpen(false);
      setSettlementOrder(orderDetails);
    },
    [cartItems, setIsCartOpen, isStoreCreditEnabled]
  );

  const toggleCart = useCallback(
    (open?: boolean) => {
      setIsCartOpen(open !== undefined ? open : !isCartOpen);
    },
    [isCartOpen, setIsCartOpen]
  );

  return {
    cartItems,
    isCartOpen,
    addToCart,
    updateCartQuantity,
    removeCartItem,
    initiateCheckout,
    cartCheckout,
    toggleCart,
    settlementOrder,
    setSettlementOrder,
    clearCart,
  };
}
