'use client';

import React, { useState, useEffect } from 'react';
import { usePathname } from 'next/navigation';
import { AuthProvider } from '@/context/AuthContext';
import { ConfigProvider, useConfig } from '@/context/ConfigContext';
import { CartProvider, useCart } from '@/context/CartContext';
import { NetworkStateBanner } from '@/components/states/NetworkState';
import { SecurityModal } from '@/components/states/SecurityModal';
import { SuccessModal } from '@/components/states/SuccessState';
import { CartDrawer } from '@/components/CartDrawer';
import { CookieConsentBanner } from '@/components/CookieConsentBanner';
import {
  OfficialCheckoutScript,
  createCartOrderPayload,
  type OrderDetails,
} from '@/components/OfficialCheckout';
import { AutonomousSettlementModal } from '@/components/AutonomousSettlementModal';
import { NavigationHeader } from '@/components/NavigationHeader';
import CommandPalette from '@/components/CommandPalette';
import { Footer } from '@/components/Footer';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { toast, Toaster } from 'sonner';
import { initTelemetry } from '@/utils/analytics';

const AppShellGlobalModals: React.FC = () => {
  const {
    triggerSuccessModal
  } = useConfig();

  const {
    isCartOpen,
    setIsCartOpen,
    cartItems,
    updateCartQuantity,
    removeFromCart,
    clearCart,
  } = useCart();

  const [settlementOrder, setSettlementOrder] = useState<OrderDetails | null>(null);

  useEffect(() => {
    initTelemetry();
  }, []);

  const handleCartCheckout = (applyWallet?: boolean) => {
    if (cartItems.length === 0) return;
    const orderDetails = createCartOrderPayload(cartItems, Boolean(applyWallet));
    setIsCartOpen(false);
    setSettlementOrder(orderDetails);
  };

  return (
    <>
      <Toaster
        position="top-right"
        closeButton
        theme="dark"
        toastOptions={{
          unstyled: false,
          className: '!bg-[#141414] !border !border-[#27272A] !text-[#FAFAFA] !font-mono !text-xs !rounded-md !shadow-none !backdrop-blur-none',
          style: {
            background: '#141414',
            color: '#FAFAFA',
            border: '1px solid #27272A',
            boxShadow: 'none',
          },
        }}
      />
      <OfficialCheckoutScript />
      <NetworkStateBanner />
      <SecurityModal />
      <SuccessModal />
      <CookieConsentBanner />
      <CommandPalette />
      <CartDrawer
        isOpen={isCartOpen}
        onClose={() => setIsCartOpen(false)}
        items={cartItems}
        onUpdateQuantity={updateCartQuantity}
        onRemoveItem={removeFromCart}
        onCheckout={handleCartCheckout}
        isLoading={Boolean(settlementOrder)}
      />
      {settlementOrder && (
        <AutonomousSettlementModal
          isOpen={Boolean(settlementOrder)}
          onClose={() => setSettlementOrder(null)}
          order={settlementOrder}
          onSuccess={async (paymentId, orderId, signature) => {
            triggerSuccessModal({
              product: settlementOrder.title,
              orderId,
              paymentId,
              auditId: settlementOrder.audit_id,
              amountInr: settlementOrder.amount_inr,
              timestamp: new Date().toISOString()
            });
            clearCart();
            setSettlementOrder(null);
          }}
          onFailure={(errMsg) => {
            toast.error(errMsg || 'Cart settlement failed.');
          }}
        />
      )}
    </>
  );
};

const AppShellLayout: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  const pathname = usePathname();
  const isOnboarding = pathname?.startsWith('/onboarding');

  return (
    <>
      {!isOnboarding && <NavigationHeader />}
      <AppShellGlobalModals />
      {children}
      {!isOnboarding && <Footer />}
    </>
  );
};

export const AppShell: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  const [queryClient] = useState(() => new QueryClient({
    defaultOptions: {
      queries: {
        staleTime: 60 * 1000,
        refetchOnWindowFocus: false,
      },
    },
  }));

  return (
    <QueryClientProvider client={queryClient}>
      <AuthProvider>
        <ConfigProvider>
          <CartProvider>
            <AppShellLayout>{children}</AppShellLayout>
          </CartProvider>
        </ConfigProvider>
      </AuthProvider>
    </QueryClientProvider>
  );
};
