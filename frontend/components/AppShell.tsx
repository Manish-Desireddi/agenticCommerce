'use client';

import React, { useState, useEffect } from 'react';
import { usePathname, useRouter } from 'next/navigation';
import { AuthProvider } from '@/context/AuthContext';
import { ConfigProvider, useConfig } from '@/context/ConfigContext';
import { CartProvider, useCart } from '@/context/CartContext';
import { NetworkStateBanner } from '@/components/states/NetworkState';
import { SecurityModal } from '@/components/states/SecurityModal';
import { SuccessModal } from '@/components/states/SuccessState';
import { CartDrawer } from '@/components/CartDrawer';
import { CookieConsentBanner } from '@/components/CookieConsentBanner';
import {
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
  const router = useRouter();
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

  // The cart drawer hands off to the review page, where the shopper confirms pincode, GST and wallet credit
  // before any settlement starts; it must never launch settlement directly.
  const handleCartCheckout = () => {
    if (cartItems.length === 0) return;
    setIsCartOpen(false);
    router.push('/checkout');
  };

  return (
    <>
      {/* Bottom-left: the cart drawer opens on the right, and top-right toasts covered its header. */}
      <Toaster
        position="bottom-left"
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
      <a
        href="#main-content"
        onClick={(e) => {
          e.preventDefault();
          const main = document.querySelector('main');
          if (main) {
            main.id = 'main-content';
            main.setAttribute('tabindex', '-1');
            (main as HTMLElement).focus();
            main.scrollIntoView();
          }
        }}
        className="sr-only focus:not-sr-only focus:fixed focus:top-2 focus:left-2 focus:z-[300] focus:rounded-md focus:bg-[#0052FF] focus:px-4 focus:py-2 focus:text-sm focus:font-semibold focus:text-white"
      >
        Skip to main content
      </a>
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
