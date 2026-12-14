'use client';
import { useDialogA11y } from '@/hooks/useDialogA11y';
import React, { useEffect, useState } from 'react';
import { createPortal } from 'react-dom';
import { StructuredNegotiationPanel } from '@/components/negotiation/StructuredNegotiationPanel';
import { useBodyScrollLock } from '@/hooks/useBodyScrollLock';

interface NegotiatorModalProps {
  isOpen: boolean;
  onClose: () => void;
  product: any;
  onDealAccepted?: (deal: any) => void;
}

export const NegotiatorModal: React.FC<NegotiatorModalProps> = ({
  isOpen,
  onClose,
  product,
  onDealAccepted,
}) => {
  const [mounted, setMounted] = useState(false);
  useBodyScrollLock(isOpen);
  const dialogRef = useDialogA11y<HTMLDivElement>(isOpen, onClose);

  useEffect(() => {
    setMounted(true);
  }, []);

  const handleClose = () => {
    onClose();
  };

  if (!isOpen || !mounted || typeof document === 'undefined') return null;

  return createPortal(
    <div
      className="fixed inset-0 z-[200] flex items-center justify-center bg-black p-4 overflow-y-auto"
      onClick={handleClose}
      role="dialog"
      aria-modal="true"
      aria-label={`Negotiate price for ${product?.title || 'this item'}`}
      ref={dialogRef}
    >
      <div
        className="w-full max-w-lg max-h-[85dvh] sm:max-h-[88dvh] my-auto flex flex-col overflow-hidden rounded-xl bg-[#141414] border border-[#27272A]"
        onClick={(e) => e.stopPropagation()}
      >
        <StructuredNegotiationPanel
          product={{
            id: product?.id,
            title: product?.title || 'Negotiated Item',
            price_inr: Number(product?.price_inr || 0),
            stock_quantity:
              typeof product?.stock === 'number'
                ? product.stock
                : typeof product?.stock_quantity === 'number'
                ? product.stock_quantity
                : typeof product?.available_stock === 'number'
                ? product.available_stock
                : 50,
            category: product?.category,
          }}
          onClose={handleClose}
          onDealAccepted={(deal) => {
            if (onDealAccepted) {
              onDealAccepted(deal);
            }
            handleClose();
          }}
        />
      </div>
    </div>,
    document.body
  );
};
