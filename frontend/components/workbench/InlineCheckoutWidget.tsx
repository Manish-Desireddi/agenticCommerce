'use client';

import React from 'react';
import { OfficialCheckout } from '@/components/OfficialCheckout';

interface InlineCheckoutWidgetProps {
  orderId: string;
  amountInr: number;
  title: string;
  productId: string;
  auditId: string;
  gatingStatus: 'APPROVED' | 'BLOCKED' | 'PENDING';
  onCheckout: () => Promise<void>;
  isProcessing: boolean;
}

export function InlineCheckoutWidget({
  orderId,
  amountInr,
  title,
  productId,
  auditId,
  gatingStatus,
  onCheckout,
  isProcessing,
}: InlineCheckoutWidgetProps) {
  return (
    <OfficialCheckout
      embedded
      order={{
        order_id: orderId,
        amount_inr: amountInr,
        title,
        product_id: productId,
        audit_id: auditId,
      }}
      onPayNow={onCheckout}
      isProcessing={isProcessing}
      gatingStatus={gatingStatus}
    />
  );
}
