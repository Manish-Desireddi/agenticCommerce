'use client';

import React from 'react';
import Script from 'next/script';
import Link from 'next/link';
import { CreditCard, ShieldCheck, ArrowRight, AlertCircle, ShieldAlert } from 'lucide-react';
import { formatINR } from '@/utils/formatters';
import { ShimmerSkeleton } from '@/components/primitives/ShimmerSkeleton';
import { MagneticButton } from '@/components/primitives/MagneticButton';
import type { Product, CartItem } from '@/types/workbench.types';
import { trackEvent, captureException } from '@/utils/analytics';

export interface OrderDetails {
  order_id: string;
  amount_inr: number;
  title: string;
  product_title?: string;
  audit_id?: string;
  product_id?: string;
  customer_email?: string;
  customer_phone?: string;
  dealToken?: string;
  negotiation_lease_id?: string;
  quantity?: number;
  isNegotiated?: boolean;
  apply_store_credit?: boolean;
}

export interface CheckoutOptions {
  negotiatedPrice?: number;
  negotiationLeaseId?: string;
  quantity?: number;
  applyStoreCredit?: boolean;
}

export function createDirectOrderPayload(
  product: Product,
  applyStoreCredit: boolean = false,
  options?: CheckoutOptions
): OrderDetails {
  const finalUnitPrice = options?.negotiatedPrice !== undefined ? options.negotiatedPrice : product.price_inr;
  const qty = options?.quantity !== undefined ? options.quantity : 1;
  const storeCredit = options?.applyStoreCredit !== undefined ? options.applyStoreCredit : applyStoreCredit;
  const leaseId = options?.negotiationLeaseId;

  return {
    order_id: `order_dir_${Math.random().toString(36).substring(2, 11)}`,
    amount_inr: parseFloat((finalUnitPrice * qty).toFixed(2)),
    title: product.title,
    product_id: product.id,
    audit_id: `aud_dir_${Math.random().toString(36).substring(2, 10)}`,
    quantity: qty,
    apply_store_credit: storeCredit,
    negotiation_lease_id: leaseId,
    dealToken: leaseId,
    isNegotiated: Boolean(leaseId || (options?.negotiatedPrice !== undefined && options.negotiatedPrice < product.price_inr)),
  };
}

export function createCartOrderPayload(
  cartItems: CartItem[],
  applyStoreCredit: boolean = false,
  options?: CheckoutOptions
): OrderDetails {
  const totalPayable = cartItems.reduce((sum, i) => sum + i.price_inr * i.quantity, 0);
  const negotiatedItem = cartItems.find((i) => i.isNegotiated || i.dealToken || i.negotiationLeaseId || (i as any).negotiation_lease_id);
  const storeCredit = options?.applyStoreCredit !== undefined ? options.applyStoreCredit : applyStoreCredit;
  const finalPayable = options?.negotiatedPrice !== undefined
    ? parseFloat((options.negotiatedPrice * (options.quantity || 1)).toFixed(2))
    : parseFloat(totalPayable.toFixed(2));
  const leaseId = options?.negotiationLeaseId || negotiatedItem?.dealToken || negotiatedItem?.negotiationLeaseId || (negotiatedItem as any)?.negotiation_lease_id;

  return {
    order_id: `order_cart_${Math.random().toString(36).substring(2, 11)}`,
    amount_inr: finalPayable,
    title: `Cart Checkout (${cartItems.length} items)`,
    audit_id: `aud_cart_${Math.random().toString(36).substring(2, 10)}`,
    dealToken: leaseId,
    negotiation_lease_id: leaseId,
    isNegotiated: Boolean(leaseId || options?.negotiatedPrice !== undefined || negotiatedItem),
    product_id: negotiatedItem?.id || cartItems[0]?.id,
    quantity: options?.quantity || negotiatedItem?.quantity || 1,
    apply_store_credit: storeCredit,
  };
}

const loadCheckoutScript = (): Promise<boolean> => {
  return new Promise((resolve) => {
    if (typeof window !== 'undefined' && (window as any).Razorpay) {
      resolve(true);
      return;
    }
    const script = document.createElement('script');
    script.src = `https://checkout.razorpay.com/v1/checkout.js`;
    script.onload = () => resolve(true);
    script.onerror = () => resolve(false);
    document.body.appendChild(script);
  });
};

async function verifyPaymentOnBackend(
  response: any,
  fallbackOrderId: string,
  onSuccess: (paymentId: string, orderId: string, signature: string) => Promise<void>
) {
  // A response without the gateway's own payment id and signature is not a payment; never invent them.
  if (!response?.razorpay_payment_id || !response?.razorpay_signature) {
    throw new Error('Payment gateway response was incomplete; the order was not paid.');
  }
  const paymentId = response.razorpay_payment_id;
  const orderId = response.razorpay_order_id || fallbackOrderId;
  const signature = response.razorpay_signature;
  await onSuccess(paymentId, orderId, signature);
}

/**
 * Creates a Razorpay payment.handler that runs backend verification, then calls onSuccess.
 * Extracted as a standalone factory to isolate side-effects from the options object.
 */
function createPaymentSuccessHandler(
  fallbackOrderId: string,
  onSuccess: (paymentId: string, orderId: string, signature: string) => Promise<void>
): (response: any) => Promise<void> {
  return async function (response: any) {
    try {
      await verifyPaymentOnBackend(response, fallbackOrderId, onSuccess);
    } catch (handlerErr: any) {
      console.warn('Payment success handler exception:', handlerErr);
    }
  };
}

function buildRazorpayOptions(
  order: OrderDetails,
  onSuccess: (paymentId: string, orderId: string, signature: string) => Promise<void>
) {
  const keyId = process.env.NEXT_PUBLIC_RAZORPAY_KEY_ID || 'rzp_test_1DP5mmOlF5G5ag';
  const amountPaise = Math.max(100, Math.round((order.amount_inr || 100) * 100));

  const options: any = {
    key: keyId,
    amount: amountPaise,
    currency: 'INR',
    name: 'Agentic Commerce',
    description: order.title || 'Agentic Purchase Order',
    image: 'https://agentic_commerce.com/favicon.png',
    handler: createPaymentSuccessHandler(order.order_id, onSuccess),
    prefill: {
      name: 'AI Agent Autonomous Buyer',
      email: order.customer_email || 'agent.buyer@example.com',
      contact: order.customer_phone || '+919876543210',
      method: 'card',
    },
    notes: {
      autonomous_buyer: 'true',
      audit_id: order.audit_id || 'aud_direct_flow',
      product_id: order.product_id || 'prod_sku',
      ...(order.dealToken ? { deal_token: order.dealToken } : {}),
      ...(order.isNegotiated ? { negotiated_deal: 'true' } : {}),
    },
    theme: {
      color: '#0052FF',
      backdrop_color: '#0A0A0A',
    },
    modal: {
      ondismiss: function () {
        console.log('Razorpay checkout window closed.');
        if (typeof document !== 'undefined') {
          document.body.style.overflow = '';
          document.documentElement.style.overflow = '';
        }
      },
    },
  };

  if (
    order.order_id &&
    order.order_id.startsWith('order_') &&
    !order.order_id.startsWith('order_test_') &&
    !order.order_id.startsWith('rzp_mock_') &&
    !order.order_id.startsWith('order_cart_') &&
    !order.order_id.startsWith('mock_')
  ) {
    options.order_id = order.order_id;
  }

  return options;
}

export interface GatewayPayment {
  paymentId: string;
  orderId: string;
  signature: string;
}

/**
 * Opens Razorpay Checkout for an order the server already created and resolves with the gateway's own
 * payment id and signature. Rejects if the shopper closes the window or the payment fails, so the caller
 * never settles an order that was not actually paid.
 */
export const collectGatewayPayment = async (params: {
  razorpayOrderId: string;
  keyId: string;
  amountInr: number;
  title?: string;
  email?: string;
  phone?: string;
}): Promise<GatewayPayment> => {
  const loaded = await loadCheckoutScript();
  if (!loaded) {
    throw new Error('Payment gateway script could not be loaded. No payment was taken.');
  }
  return new Promise<GatewayPayment>((resolve, reject) => {
    const rzp = new (window as any).Razorpay({
      key: params.keyId,
      order_id: params.razorpayOrderId,
      amount: Math.round(params.amountInr * 100),
      currency: 'INR',
      name: 'Agentic Commerce',
      description: params.title || 'Agentic Commerce order',
      prefill: { email: params.email || undefined, contact: params.phone || undefined },
      theme: { color: '#0052FF', backdrop_color: '#0A0A0A' },
      handler: (response: any) => {
        resolve({
          paymentId: response.razorpay_payment_id,
          orderId: response.razorpay_order_id,
          signature: response.razorpay_signature,
        });
      },
      modal: {
        ondismiss: () => reject(new Error('Payment was cancelled before completion. No payment was taken.')),
      },
    });
    rzp.on('payment.failed', (resp: any) => {
      reject(new Error(resp?.error?.description || 'Payment failed at the gateway.'));
    });
    rzp.open();
  });
};

export const triggerOfficialCheckout = async (
  order: OrderDetails,
  onSuccess: (paymentId: string, orderId: string, signature: string) => Promise<void>,
  onFailure: (errorMessage: string) => void
) => {
  try {
    trackEvent('checkout_initiated', {
      order_id: order.order_id,
      amount_inr: order.amount_inr,
      product_id: order.product_id,
    });
    const loaded = await loadCheckoutScript();
    if (!loaded) {
      onFailure('Failed to load official Razorpay checkout.js script. Please check network connectivity.');
      return;
    }

    const options = buildRazorpayOptions(order, onSuccess);
    const rzp = new (window as any).Razorpay(options);

    const unhandledRejectionHandler = (event: PromiseRejectionEvent) => {
      if (
        event.reason &&
        typeof event.reason.message === 'string' &&
        (event.reason.message.includes('Sentry') ||
          event.reason.message.includes('Sardine') ||
          event.reason.message.includes('tracking') ||
          event.reason.message.includes('blocked'))
      ) {
        console.warn('Suppressed tracking blocker exception:', event.reason.message);
        event.preventDefault();
      }
    };
    window.addEventListener('unhandledrejection', unhandledRejectionHandler);

    rzp.on('payment.failed', function (resp: any) {
      window.removeEventListener('unhandledrejection', unhandledRejectionHandler);
      if (typeof document !== 'undefined') {
        document.body.style.overflow = '';
        document.documentElement.style.overflow = '';
      }
      const desc = resp.error?.description || resp.error?.reason || 'Payment authorization failed.';
      captureException(resp.error || new Error(desc), { order_id: order.order_id });
      onFailure(desc);
    });

    const originalSuccess = options.handler;
    options.handler = async function (response: any) {
      window.removeEventListener('unhandledrejection', unhandledRejectionHandler);
      if (typeof document !== 'undefined') {
        document.body.style.overflow = '';
        document.documentElement.style.overflow = '';
      }
      await originalSuccess(response);
    };

    rzp.open();
  } catch (err: any) {
    if (typeof document !== 'undefined') {
      document.body.style.overflow = '';
      document.documentElement.style.overflow = '';
    }
    console.error('Razorpay initialization exception:', err);
    captureException(err, { order_id: order.order_id, context: 'razorpay_init' });
    onFailure(`Could not initialize Razorpay modal: ${err.message || 'Unknown initialization error'}`);
  }
};

export const OfficialCheckoutScript: React.FC = () => {
  return (
    <Script
      id="agentic_commerce-checkout-js"
      src="https://checkout.razorpay.com/v1/checkout.js"
      strategy="lazyOnload"
    />
  );
};

export interface OfficialCheckoutProps {
  order: OrderDetails;
  embedded?: boolean;
  onSuccess?: (paymentId: string, orderId: string, signature: string) => Promise<void>;
  onFailure?: (errorMessage: string) => void;
  onPayNow?: () => Promise<void>;
  isProcessing?: boolean;
  gatingStatus?: 'APPROVED' | 'BLOCKED' | 'PENDING';
  className?: string;
}

export const OfficialCheckout: React.FC<OfficialCheckoutProps> = ({
  order,
  embedded = false,
  onSuccess,
  onFailure,
  onPayNow,
  isProcessing = false,
  gatingStatus = 'APPROVED',
  className = '',
}) => {
  if (isProcessing) {
    return <ShimmerSkeleton variant="card" className="w-full h-40 rounded-lg" />;
  }

  const getStatusColor = () => {
    switch (gatingStatus) {
      case 'APPROVED': return 'bg-[#059669] text-white font-bold border-transparent';
      case 'BLOCKED': return 'bg-[#DC2626] text-white font-bold border-transparent';
      case 'PENDING': return 'bg-[#D97706] text-white font-bold border-transparent';
      default: return 'bg-[#1E1E1E] text-blade-text-muted border-[#27272A]';
    }
  };

  const handlePay = async () => {
    if (onPayNow) {
      await onPayNow();
    } else {
      await triggerOfficialCheckout(
        order,
        onSuccess || (async () => {}),
        onFailure || ((err) => console.error('Checkout error:', err))
      );
    }
  };

  return (
    <div className={`p-4 sm:p-5 border border-[#27272A] rounded-lg bg-[#141414] ${className}`}>
      <div className="flex items-start justify-between mb-3">
        <div className="flex flex-col">
          <h3 className="text-base sm:text-lg font-semibold text-blade-text-primary">{order.title}</h3>
          <p className="text-xs font-mono text-blade-text-muted mt-0.5">Order: {order.order_id}</p>
        </div>
        <div className={`px-2.5 py-1 text-[10px] font-bold tracking-wide uppercase border rounded flex items-center gap-1.5 ${getStatusColor()}`}>
          {gatingStatus === 'APPROVED' ? <ShieldCheck className="w-3 h-3" /> : <ShieldAlert className="w-3 h-3" />}
          {gatingStatus}
        </div>
      </div>

      {gatingStatus !== 'APPROVED' && (
        <div className="mb-4 p-3 bg-[#1E1E1E] border border-[#D97706] rounded-lg flex items-start gap-2.5 text-xs text-[#FAFAFA] font-sans">
          <AlertCircle className="w-4 h-4 text-[#D97706] shrink-0 mt-0.5" />
          <div className="flex-1 space-y-1">
            <p className="font-medium text-[#FAFAFA]">
              Above your single-order spend limit. Verify or raise your limit to continue.
            </p>
            <div className="flex items-center gap-3 pt-1 font-mono text-[11px]">
              <Link href="/profile" className="text-blade-primary-accent hover:underline font-bold inline-flex items-center gap-1">
                Adjust Mandate Limits <ArrowRight className="w-3 h-3" />
              </Link>
            </div>
          </div>
        </div>
      )}

      <div className="flex items-end justify-between mt-4">
        <div className="flex flex-col">
          <span className="text-xs text-blade-text-muted mb-0.5 font-mono">Total Payable</span>
          <span className="text-2xl font-bold text-blade-text-primary font-mono tabular-nums">
            ₹{formatINR(order.amount_inr || 0)}
          </span>
        </div>

        {gatingStatus === 'PENDING' ? (
          <MagneticButton
            onClick={handlePay}
            variant="primary"
            icon={<ShieldCheck className="w-4 h-4 text-white" />}
            className="text-white font-semibold cursor-pointer bg-[#D97706] hover:bg-amber-600 border border-transparent tap-target-44 min-h-[44px] h-10 px-4 rounded-md text-xs sm:text-sm whitespace-nowrap"
          >
            <span>Approve Step-Up &amp; Pay Now</span>
            <ArrowRight className="w-4 h-4 ml-1" />
          </MagneticButton>
        ) : (
          <MagneticButton
            onClick={handlePay}
            disabled={gatingStatus !== 'APPROVED'}
            variant={gatingStatus === 'APPROVED' ? 'primary' : 'secondary'}
            icon={<CreditCard className="w-4 h-4" />}
            className={gatingStatus === 'APPROVED' ? 'text-white font-semibold cursor-pointer tap-target-44 min-h-[44px] h-10 px-4 rounded-md text-xs sm:text-sm whitespace-nowrap' : 'opacity-60 cursor-not-allowed min-h-[44px] h-10 px-4 rounded-md text-xs sm:text-sm whitespace-nowrap'}
          >
            <span>Pay Now</span>
            <ArrowRight className="w-4 h-4 ml-1" />
          </MagneticButton>
        )}
      </div>
    </div>
  );
};
