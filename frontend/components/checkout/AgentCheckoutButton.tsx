"use client";

import React, { useState, useEffect } from 'react';
import { createPortal } from 'react-dom';
import { useRouter } from 'next/navigation';
import { toast } from 'sonner';
import { ShoppingBag, CalendarClock, Sliders, ShieldCheck } from 'lucide-react';
import { AutonomousSettlementModal } from '@/components/AutonomousSettlementModal';
import { MandateModal } from '@/components/checkout/MandateModal';
import { StructuredNegotiationPanel } from '@/components/negotiation/StructuredNegotiationPanel';
import { useCart } from '@/context/CartContext';

interface AgentCheckoutButtonProps {
  productId: string;
  productTitle?: string;
  category?: string;
  amountInr?: number;
  stock?: number;
}

export function AgentCheckoutButton({
  productId,
  productTitle = 'Catalog Product',
  category = 'Electronics',
  amountInr = 1000,
  stock = 50,
}: AgentCheckoutButtonProps) {
  const router = useRouter();
  const { addToCart } = useCart();
  const [isMandateModalOpen, setIsMandateModalOpen] = useState(false);
  const [isSettlementOpen, setIsSettlementOpen] = useState(false);
  const [isNegotiatorOpen, setIsNegotiatorOpen] = useState(false);

  const catLower = (category || '').toLowerCase();
  const isPerishable = ['dairy', 'bakery', 'groceries', 'food', 'beverages'].includes(catLower);

  useEffect(() => {
    if (isNegotiatorOpen) {
      document.body.style.overflow = 'hidden';
      document.documentElement.style.overflow = 'hidden';
    } else {
      document.body.style.overflow = '';
      document.documentElement.style.overflow = '';
    }
    return () => {
      document.body.style.overflow = '';
      document.documentElement.style.overflow = '';
    };
  }, [isNegotiatorOpen]);

  const handleAddToCart = () => {
    addToCart({
      id: productId,
      title: productTitle,
      price_inr: amountInr,
      category,
      in_stock: true,
      quantity: 1,
    } as any);
    toast.success(`Added ${productTitle} to bag`);
  };

  return (
    <div className="space-y-3 w-full">
      {/* Primary Top Row: Equal grid-cols-2 Buy Now + Add to Cart */}
      <div className="grid grid-cols-2 gap-3 w-full">
        <button
          aria-label="Buy Now"
          onClick={() => setIsSettlementOpen(true)}
          className="tap-target-44 min-h-[44px] h-10 w-full px-4 bg-[#0052FF] hover:bg-[#0043D1] active:bg-[#0035A8] text-white text-xs sm:text-sm font-bold rounded-md text-center transition-colors flex items-center justify-center gap-2 cursor-pointer whitespace-nowrap"
        >
          <ShoppingBag className="w-3.5 h-3.5 shrink-0 fill-none stroke-current" strokeWidth={2} />
          <span>Buy Now</span>
        </button>

        <button
          aria-label="Add to Cart"
          onClick={handleAddToCart}
          className="tap-target-44 min-h-[44px] h-10 w-full px-4 bg-[#1E1E1E] hover:bg-[#262626] border border-[#27272A] hover:border-[#0052FF] text-[#FAFAFA] text-xs sm:text-sm font-bold rounded-md text-center transition-colors flex items-center justify-center gap-2 cursor-pointer whitespace-nowrap"
        >
          <ShoppingBag className="w-3.5 h-3.5 text-[#71717A] shrink-0" />
          <span>Add to Cart</span>
        </button>
      </div>

      {/* Secondary Row: Single Full-Width Action */}
      {isPerishable ? (
        <button
          aria-label="Subscribe & Save (-10% Recurring Mandate)"
          onClick={() => setIsMandateModalOpen(true)}
          className="tap-target-44 min-h-[44px] h-10 w-full px-4 bg-[#1E1E1E] hover:bg-[#262626] border border-[#27272A] hover:border-[#0052FF] text-[#FAFAFA] text-xs sm:text-sm font-bold rounded-md text-center transition-colors flex items-center justify-center gap-2 cursor-pointer whitespace-nowrap"
        >
          <CalendarClock className="w-4 h-4 text-[#0052FF] shrink-0" />
          <span>Subscribe &amp; Save (-10% Recurring Mandate)</span>
        </button>
      ) : (
        <button
          aria-label="Negotiate Price (Bulk / Custom Offer)"
          onClick={() => setIsNegotiatorOpen(true)}
          className="tap-target-44 min-h-[44px] h-10 w-full px-4 bg-[#1E1E1E] hover:bg-[#262626] border border-[#27272A] hover:border-[#0052FF] text-[#FAFAFA] text-xs sm:text-sm font-bold rounded-md text-center transition-colors flex items-center justify-center gap-2 cursor-pointer whitespace-nowrap"
        >
          <Sliders className="w-4 h-4 text-[#0052FF] shrink-0" />
          <span>Negotiate Price (Bulk / Custom Offer)</span>
        </button>
      )}

      <AutonomousSettlementModal
        isOpen={isSettlementOpen}
        onClose={() => setIsSettlementOpen(false)}
        productId={productId}
        productTitle={productTitle}
        amountInr={amountInr}
        onSuccess={async () => {
          setIsSettlementOpen(false);
          router.push('/orders');
        }}
      />

      <MandateModal
        isOpen={isMandateModalOpen}
        onClose={() => setIsMandateModalOpen(false)}
        productId={productId}
        productTitle={productTitle}
        category={category}
        amountInr={amountInr}
      />

      {isNegotiatorOpen && typeof document !== 'undefined' && createPortal(
        <div
          className="fixed inset-0 z-[200] flex items-center justify-center p-4 overflow-y-auto bg-black/80"
          onClick={() => setIsNegotiatorOpen(false)}
          role="dialog"
          aria-modal="true"
        >
          <div
            className="w-full max-w-lg"
            onClick={(e) => e.stopPropagation()}
          >
            <StructuredNegotiationPanel
              product={{
                id: productId,
                title: productTitle,
                price_inr: amountInr,
                stock_quantity: stock,
                category,
              }}
              onClose={() => setIsNegotiatorOpen(false)}
              onDealAccepted={() => setIsNegotiatorOpen(false)}
            />
          </div>
        </div>,
        document.body
      )}
    </div>
  );
}
