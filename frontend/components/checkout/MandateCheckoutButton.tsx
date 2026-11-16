'use client';

import React, { useState } from 'react';
import { Repeat } from 'lucide-react';
import { MandateModal } from '@/components/checkout/MandateModal';

export function MandateCheckoutButton({
  productId,
  price,
  productTitle,
  category
}: {
  productId: string;
  price: number;
  productTitle?: string;
  category?: string;
}) {
  const [isModalOpen, setIsModalOpen] = useState(false);

  return (
    <>
      <button
        aria-label="Subscribe and Save Mandate"
        onClick={() => setIsModalOpen(true)}
        className="flex-1 h-10 flex items-center justify-center gap-2 px-4 rounded-[5px] font-semibold text-xs transition-all active:scale-95 disabled:opacity-50 font-sans bg-[#1E1E1E] hover:bg-[#262626] text-[#FAFAFA] border border-[#27272A] hover:border-[#3F3F46] cursor-pointer"
        title="Set up a recurring order"
      >
        <Repeat className="w-4 h-4" />
        <span>Subscribe & Save (10% Off)</span>
      </button>

      <MandateModal
        isOpen={isModalOpen}
        onClose={() => setIsModalOpen(false)}
        productId={productId}
        productTitle={productTitle}
        category={category}
        amountInr={price}
      />
    </>
  );
}
