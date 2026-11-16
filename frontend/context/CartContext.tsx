'use client';

import React, { createContext, useContext, useState, useCallback, useEffect, useMemo } from 'react';
import type { CartItem } from '@/types/workbench.types';
export type { CartItem };

export interface CartContextType {
  items: CartItem[];
  cartItems: CartItem[];
  cartTotal: number;
  isCartOpen: boolean;
  setIsCartOpen: (open: boolean) => void;
  addToCart: (product: Omit<CartItem, 'quantity'> & { quantity?: number }) => void;
  updateQuantity: (productId: string, delta: number) => void;
  updateCartQuantity: (productId: string, delta: number) => void;
  removeFromCart: (productId: string) => void;
  clearCart: () => void;
  isStoreCreditEnabled: boolean;
  setIsStoreCreditEnabled: (enabled: boolean | ((prev: boolean) => boolean)) => void;
}

const CartContext = createContext<CartContextType | undefined>(undefined);

export const CartProvider: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  const [cartItems, setCartItems] = useState<CartItem[]>([]);
  const [isCartOpen, setIsCartOpen] = useState<boolean>(false);
  const [isStoreCreditEnabled, setIsStoreCreditEnabled] = useState<boolean>(false);
  const [isInitialized, setIsInitialized] = useState(false);

  // Load from localStorage on mount
  useEffect(() => {
    try {
      const stored = localStorage.getItem('agentic_commerce_cart');
      if (stored) {
        setCartItems(JSON.parse(stored));
      }
    } catch (e) {
      console.error('Failed to load cart', e);
    }
    setIsInitialized(true);
  }, []);

  // Sync to localStorage on change
  useEffect(() => {
    if (isInitialized) {
      localStorage.setItem('agentic_commerce_cart', JSON.stringify(cartItems));
    }
  }, [cartItems, isInitialized]);

  const addToCart = useCallback((product: Omit<CartItem, 'quantity'> & { quantity?: number }) => {
    setCartItems((prev) => {
      const existing = prev.find((item) => item.id === product.id);
      if (existing) {
        return prev.map((item) =>
          item.id === product.id
            ? {
                ...item,
                ...product,
                quantity: item.quantity + (product.quantity || 1),
                dealToken: product.dealToken || item.dealToken,
                negotiationLeaseId: product.negotiationLeaseId || (product as any).negotiation_lease_id || item.negotiationLeaseId,
                negotiation_lease_id: (product as any).negotiation_lease_id || product.negotiationLeaseId || item.negotiation_lease_id,
                negotiatedPrice: product.negotiatedPrice || item.negotiatedPrice,
                originalPrice: product.originalPrice || item.originalPrice,
                isNegotiated: product.isNegotiated ?? item.isNegotiated,
                price_inr: product.negotiatedPrice || product.price_inr || item.price_inr
              }
            : item
        );
      }
      return [
        ...prev,
        {
          ...product,
          quantity: product.quantity || 1,
          dealToken: product.dealToken,
          negotiationLeaseId: product.negotiationLeaseId || (product as any).negotiation_lease_id,
          negotiation_lease_id: (product as any).negotiation_lease_id || product.negotiationLeaseId,
          negotiatedPrice: product.negotiatedPrice,
          originalPrice: product.originalPrice,
          isNegotiated: product.isNegotiated
        }
      ];
    });
    setIsCartOpen(true);
  }, []);

  const updateCartQuantity = useCallback((productId: string, delta: number) => {
    setCartItems((prev) =>
      prev
        .map((item) => {
          if (item.id === productId) {
            const newQty = item.quantity + delta;
            return newQty > 0 ? { ...item, quantity: newQty } : null;
          }
          return item;
        })
        .filter((item): item is CartItem => item !== null)
    );
  }, []);

  const removeFromCart = useCallback((productId: string) => {
    setCartItems((prev) => prev.filter((item) => item.id !== productId));
  }, []);

  const clearCart = useCallback(() => {
    setCartItems([]);
  }, []);

  const cartTotal = useMemo(() => {
    return cartItems.reduce((acc, it) => {
      const price = Number(it.negotiatedPrice || it.price_inr || 0);
      const qty = Number(it.quantity || 1);
      return acc + (price * qty);
    }, 0);
  }, [cartItems]);

  return (
    <CartContext.Provider
      value={{
        items: cartItems,
        cartItems,
        cartTotal,
        isCartOpen,
        setIsCartOpen,
        addToCart,
        updateQuantity: updateCartQuantity,
        updateCartQuantity,
        removeFromCart,
        clearCart,
        isStoreCreditEnabled,
        setIsStoreCreditEnabled,
      }}
    >
      {children}
    </CartContext.Provider>
  );
};

export const useCart = (): CartContextType => {
  const context = useContext(CartContext);
  if (!context) {
    throw new Error('useCart must be used within a CartProvider');
  }
  return context;
};
