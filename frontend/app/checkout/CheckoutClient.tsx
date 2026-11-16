"use client";

import React, { useEffect, useState, Suspense, useMemo } from 'react';
import { useSearchParams, useRouter } from 'next/navigation';
import {
  ShieldCheck,
  CreditCard,
  Lock,
  ArrowLeft,
  Loader2,
  AlertCircle,
  Trash2,
  Plus,
  Minus,
  KeyRound,
  CheckCircle2,
  ShoppingBag,
  MapPin,
  Truck,
  Layers,
  ChevronDown,
  ChevronUp,
  Clock,
  Wallet
} from 'lucide-react';
import Link from 'next/link';
import { AutonomousSettlementModal } from '@/components/AutonomousSettlementModal';
import { BreadcrumbNav } from '@/components/BreadcrumbNav';
import { toast } from 'sonner';
import { authFetch } from '@/utils/apiConfig';
import { formatINR } from '@/utils/formatters';
import { useCart } from '@/context/CartContext';
import { useConfig } from '@/context/ConfigContext';

interface TrancheItem {
  tranche_index: number;
  tranche_total_count: number;
  amount_inr: number;
  milestone_name: string;
  status: string;
}

interface TrancheSchedule {
  total_amount_inr: number;
  is_multi_tranche: boolean;
  tranche_count: number;
  ceiling_inr: number;
  tranches: TrancheItem[];
}

const RAZORPAY_TEST_MODE_CEILING_INR = 40000.00;

function parseIndianPincode(pin: string) {
  const clean = pin.trim();
  const isValid = /^[1-9][0-9]{5}$/.test(clean);
  if (!isValid) {
    return {
      isValid: false,
      stateName: 'Invalid Pincode',
      isIntraState: false,
      deliveryEta: '3-5 business days',
      zone: 'Standard Transit',
    };
  }
  const prefix2 = clean.substring(0, 2);
  const prefix3 = clean.substring(0, 3);
  const isKarnataka = ['56', '57', '58', '59'].includes(prefix2);

  let state = 'Rest of India';
  let eta = '3-5 business days';
  let zone = 'National Express';

  if (isKarnataka) {
    state = 'Karnataka (Intra-State)';
    eta = prefix3 === '560' ? '1 business day (Bangalore Same-Day/Next-Day)' : '1-2 business days (Karnataka Express)';
    zone = 'Local Hub (BLR-01)';
  } else if (['11', '12', '13'].includes(prefix2)) {
    state = 'Delhi NCR';
    eta = '2 business days';
    zone = 'Northern Metro Hub';
  } else if (['40', '41', '42'].includes(prefix2)) {
    state = 'Maharashtra';
    eta = '2-3 business days';
    zone = 'Western Metro Hub';
  } else if (['60', '61', '62', '63'].includes(prefix2)) {
    state = 'Tamil Nadu';
    eta = '2-3 business days';
    zone = 'Southern Metro Hub';
  } else if (['50', '51', '52', '53'].includes(prefix2)) {
    state = 'Telangana / Andhra Pradesh';
    eta = '2-3 business days';
    zone = 'Southern Regional Hub';
  } else if (['70', '71', '72'].includes(prefix2)) {
    state = 'West Bengal';
    eta = '3 business days';
    zone = 'Eastern Metro Hub';
  }

  return {
    isValid: true,
    stateName: state,
    isIntraState: isKarnataka,
    deliveryEta: eta,
    zone,
  };
}

function CheckoutContent() {
  const searchParams = useSearchParams();
  const router = useRouter();
  const productId = searchParams.get('productId');

  const { items, updateQuantity, removeFromCart, cartTotal, addToCart, clearCart } = useCart();
  const { config } = useConfig();

  const [loading, setLoading] = useState(true);
  const [checkoutState, setCheckoutState] = useState<'idle' | 'processing' | 'success' | 'error' | 'gated' | 'circuit_break'>('idle');
  const [errorMsg, setErrorMsg] = useState('');
  const [gatedReason, setGatedReason] = useState('');
  const [isSettlementModalOpen, setIsSettlementModalOpen] = useState(false);
  const [settlementPayload, setSettlementPayload] = useState<any>(null);

  // Indian Delivery Pincode State (Default Bangalore 560001)
  const [pincode, setPincode] = useState<string>('560001');

  // High-Ticket Tranche State
  const [trancheSchedule, setTrancheSchedule] = useState<TrancheSchedule | null>(null);
  const [isTrancheExpanded, setIsTrancheExpanded] = useState<boolean>(false);
  const [currentTrancheIndex, setCurrentTrancheIndex] = useState<number>(1);

  // Step-Up 2FA Challenge State
  const [stepUpOtp, setStepUpOtp] = useState('');
  const [isRequestingOtp, setIsRequestingOtp] = useState(false);
  const [isVerifyingOtp, setIsVerifyingOtp] = useState(false);
  const [stepUpToken, setStepUpToken] = useState<string | null>(null);

  // Store Credit Wallet Balance State
  const [walletBalance, setWalletBalance] = useState<number>(0);
  const [applyWalletCredit, setApplyWalletCredit] = useState<boolean>(false);

  useEffect(() => {
    let isMounted = true;
    const fetchWallet = async () => {
      try {
        const res = await authFetch('/commerce/user-profile');
        if (res.ok) {
          const data = await res.json();
          if (isMounted && data && typeof data.store_credit_balance_inr === 'number') {
            setWalletBalance(data.store_credit_balance_inr);
          }
        }
      } catch (e) {
        console.debug('Failed to fetch wallet balance in checkout:', e);
      }
    };
    fetchWallet();
    return () => { isMounted = false; };
  }, []);

  // Hydrate single product from URL if provided and not yet in cart
  useEffect(() => {
    let isMounted = true;

    if (!productId) {
      setLoading(false);
      return;
    }

    const fetchAndAddProduct = async () => {
      try {
        const res = await authFetch(`/commerce/product/${productId}`);
        if (res.ok && isMounted) {
          const data = await res.json();
          const p = data.product;
          if (p) {
            const exists = items.some((i) => i.id === p.id);
            if (!exists) {
              addToCart({
                id: p.id,
                title: p.title,
                price_inr: p.price_inr,
                category: p.category,
                image_url: p.image_url,
                quantity: 1,
              });
            }
          }
        }
      } catch (err: any) {
        console.error('Failed to hydrate product from URL', err);
      } finally {
        if (isMounted) setLoading(false);
      }
    };

    fetchAndAddProduct();
    return () => {
      isMounted = false;
    };
  }, [productId]);

  useEffect(() => {
    if (!productId) {
      setLoading(false);
    }
  }, [productId]);

  // Pincode and GST Analysis
  const pincodeAnalysis = useMemo(() => {
    return parseIndianPincode(pincode);
  }, [pincode]);

  // Statutory Indian GST Breakdown (Tax-Inclusive Retail Standard)
  const taxBreakdown = useMemo(() => {
    const total = cartTotal || 0;
    const base = Math.round((total / 1.18) * 100) / 100;
    const totalGst = Math.round((total - base) * 100) / 100;

    if (pincodeAnalysis.isIntraState) {
      // Intra-state (Karnataka): CGST 9% + SGST 9%
      const cgst = Math.round((totalGst / 2) * 100) / 100;
      const sgst = Math.round((totalGst - cgst) * 100) / 100;
      return {
        taxableBase: base,
        totalGst,
        isIntraState: true,
        cgstAmount: cgst,
        sgstAmount: sgst,
        igstAmount: 0,
        cgstRate: '9%',
        sgstRate: '9%',
        igstRate: '0%',
      };
    } else {
      // Inter-state: IGST 18%
      return {
        taxableBase: base,
        totalGst,
        isIntraState: false,
        cgstAmount: 0,
        sgstAmount: 0,
        igstAmount: totalGst,
        cgstRate: '0%',
        sgstRate: '0%',
        igstRate: '18%',
      };
    }
  }, [cartTotal, pincodeAnalysis.isIntraState]);

  // High-Ticket Tranche Schedule Calculation
  useEffect(() => {
    const total = cartTotal || 0;
    if (total <= RAZORPAY_TEST_MODE_CEILING_INR) {
      setTrancheSchedule(null);
      return;
    }

    const fetchTranches = async () => {
      try {
        const res = await authFetch('/checkout/tranches/calculate', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            total_amount_inr: total,
            ceiling_inr: RAZORPAY_TEST_MODE_CEILING_INR,
          }),
        });
        if (res.ok) {
          const data = await res.json();
          setTrancheSchedule(data);
          return;
        }
      } catch {
        // Fallback calculation
      }

      // Local fallback calculation matching backend logic
      const count = Math.ceil(total / RAZORPAY_TEST_MODE_CEILING_INR);
      const milestoneNames = [
        'Milestone 1: Procurement & Reservation Lock',
        'Milestone 2: Security & Allocation Verification',
        'Milestone 3: Quality Compliance & Packaging',
        'Milestone 4: Dispatch & Transit Handover',
        'Milestone 5: Final Delivery Clearance',
        'Milestone 6: Extended Warranty Activation',
      ];
      let remaining = total;
      const tranches: TrancheItem[] = [];
      for (let i = 1; i <= count; i++) {
        const amt = i === count ? Math.round(remaining * 100) / 100 : RAZORPAY_TEST_MODE_CEILING_INR;
        remaining -= amt;
        tranches.push({
          tranche_index: i,
          tranche_total_count: count,
          amount_inr: amt,
          milestone_name: milestoneNames[i - 1] || `Milestone ${i}: Tranche Settlement`,
          status: 'PENDING',
        });
      }
      setTrancheSchedule({
        total_amount_inr: total,
        is_multi_tranche: true,
        tranche_count: count,
        ceiling_inr: RAZORPAY_TEST_MODE_CEILING_INR,
        tranches,
      });
    };

    fetchTranches();
  }, [cartTotal]);

  const handleRequestOtp = async () => {
    setIsRequestingOtp(true);
    try {
      const res = await authFetch('/commerce/stepup/generate-otp', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ order_ref: `chk_${Date.now().toString(36)}` }),
      });
      const data = await res.json();
      if (!res.ok) {
        throw new Error(data.detail || 'Failed to generate step-up OTP');
      }
      if (data.dev_otp) {
        setStepUpOtp(data.dev_otp);
      }
      toast.success(data.message || '6-digit OTP dispatched to your registered device');
    } catch (err: any) {
      toast.error(err.message || 'Failed to request step-up OTP');
    } finally {
      setIsRequestingOtp(false);
    }
  };

  const handleVerifyOtp = async () => {
    if (!stepUpOtp || stepUpOtp.length < 6) {
      toast.error('Please enter a valid 6-digit OTP');
      return;
    }
    setIsVerifyingOtp(true);
    try {
      const res = await authFetch('/commerce/stepup/verify-otp', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ otp: stepUpOtp }),
      });
      const data = await res.json();
      if (!res.ok) {
        throw new Error(data.detail || 'Invalid or expired OTP');
      }
      setStepUpToken(data.step_up_token);
      toast.success('Step-up 2FA verified successfully. Authorization token granted.');
      await executeOrderCreation(data.step_up_token);
    } catch (err: any) {
      toast.error(err.message || 'OTP verification failed');
    } finally {
      setIsVerifyingOtp(false);
    }
  };

  const executeOrderCreation = async (verifiedToken?: string) => {
    if (items.length === 0) {
      toast.error('Your cart is empty');
      return;
    }

    if (!pincodeAnalysis.isValid) {
      toast.error('Please enter a valid 6-digit Indian delivery pincode');
      return;
    }

    setCheckoutState('processing');
    setErrorMsg('');
    setGatedReason('');

    const tokenToUse = verifiedToken || stepUpToken || undefined;
    const orderItems = items.map((i) => ({
      product_id: i.id,
      quantity: i.quantity,
      price_inr: Number(i.negotiatedPrice || i.price_inr),
      title: i.title,
    }));

    try {
      const dynamicIntent =
        searchParams.get('intent') ||
        `Direct purchase for ${items.length} cart line item(s) to ${pincode} (${pincodeAnalysis.stateName}) totalling ₹${formatINR(cartTotal)}`;

      const isMultiTranche = Boolean(trancheSchedule && trancheSchedule.is_multi_tranche);
      const targetAmount = isMultiTranche
        ? trancheSchedule!.tranches[currentTrancheIndex - 1]?.amount_inr || RAZORPAY_TEST_MODE_CEILING_INR
        : cartTotal;

      const orderPayload: any = {
        product_id: items[0]?.id,
        items: orderItems,
        amount_inr: isMultiTranche ? targetAmount : cartTotal,
        total_amount_inr: cartTotal,
        user_intent: dynamicIntent,
        step_up_token: tokenToUse,
        step_up_verified: Boolean(tokenToUse),
        delivery_pincode: pincode,
        delivery_zone: pincodeAnalysis.zone,
        delivery_eta: pincodeAnalysis.deliveryEta,
        tax_classification: pincodeAnalysis.isIntraState ? 'INTRA_STATE_CGST_SGST' : 'INTER_STATE_IGST',
        is_multi_tranche: isMultiTranche,
        tranche_index: isMultiTranche ? currentTrancheIndex : 1,
        tranche_total_count: isMultiTranche ? trancheSchedule!.tranche_count : 1,
        apply_store_credit: applyWalletCredit,
      };

      const res = await authFetch('/commerce/create-order', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(orderPayload),
      });

      const data = await res.json();

      if (!res.ok) {
        if (res.status === 403 || data.status === 'STEP_UP_REQUIRED') {
          setCheckoutState('gated');
          setGatedReason(data.detail || data.reason || 'High-ticket transaction requires step-up authorization.');
          toast.warning('Transaction requires step-up verification.');
          return;
        }
        throw new Error(data.detail || 'Order settlement initiation failed.');
      }

      if (data.status === 'STEP_UP_REQUIRED') {
        setCheckoutState('gated');
        setGatedReason(data.detail || 'This order is above your spend limit. Extra verification is required.');
        toast.warning('Step-up authorization challenge required.');
        return;
      }

      const payload = {
        order_id: data.order_id,
        amount_inr: data.amount_inr ?? targetAmount,
        title: isMultiTranche
          ? `${items[0]?.title || 'Order'} - Tranche ${currentTrancheIndex} of ${trancheSchedule!.tranche_count}`
          : items.length === 1
          ? items[0].title
          : `Cart Bundle (${items.length} items)`,
        product_title: isMultiTranche
          ? `${items[0]?.title || 'Order'} - Tranche ${currentTrancheIndex} of ${trancheSchedule!.tranche_count}`
          : items.length === 1
          ? items[0].title
          : `Cart Bundle (${items.length} items)`,
        product_id: data.product_id || items[0]?.id,
        audit_id: data.audit_id || '',
        items: orderItems,
        step_up_token: tokenToUse,
        razorpay_order_id: data.razorpay_order_id,
        razorpay_key_id: data.razorpay_key_id,
        gating_signature: data.gating_signature,
        is_multi_tranche: isMultiTranche,
        tranche_index: currentTrancheIndex,
        apply_store_credit: applyWalletCredit,
      };

      setSettlementPayload(payload);
      setCheckoutState('success');
      setIsSettlementModalOpen(true);
      toast.success(
        isMultiTranche
          ? `Tranche ${currentTrancheIndex} of ${trancheSchedule!.tranche_count} authorization prepared.`
          : 'Order verified and cryptographic policy clearance granted.'
      );
    } catch (err: any) {
      setCheckoutState('error');
      setErrorMsg(err.message || 'Checkout failed');
      toast.error(err.message || 'Checkout failed');
    }
  };

  const handleAgenticCheckout = async () => {
    await executeOrderCreation();
  };

  if (loading) {
    return (
      <div className="min-h-screen flex items-center justify-center bg-blade-canvas-bg font-sans">
        <Loader2 className="w-8 h-8 animate-spin text-blade-primary-accent" />
      </div>
    );
  }

  if (items.length === 0) {
    return (
      <div className="min-h-screen flex items-center justify-center bg-blade-canvas-bg text-blade-text-primary font-sans p-4">
        <div className="blade-card p-8 text-center space-y-4 max-w-md w-full bg-[#141414] border border-[#27272A]">
          <div className="w-12 h-12 rounded-full bg-[#1E1E1E] border border-[#27272A] text-blade-primary-accent flex items-center justify-center mx-auto">
            <ShoppingBag className="w-6 h-6" />
          </div>
          <h1 className="text-xl font-bold text-blade-text-primary">Your Cart is Empty</h1>
          <p className="text-xs text-blade-text-muted">
            You do not have any items in your active shopping cart. Explore the catalog to discover products and initiate checkout.
          </p>
          <Link
            href="/products"
            className="blade-btn-primary inline-flex items-center justify-center gap-2 py-2.5 px-4 rounded-md text-xs font-semibold text-white cursor-pointer"
          >
            <ArrowLeft className="w-4 h-4" /> Browse Catalog
          </Link>
        </div>
      </div>
    );
  }

  return (
    <div className="min-h-screen bg-blade-canvas-bg text-blade-text-primary font-sans selection:bg-[#0052FF]">
      <div className="w-full max-w-[94vw] 2xl:max-w-[1680px] mx-auto px-4 sm:px-8 lg:px-12 py-6 space-y-6">
        <BreadcrumbNav
          items={[
            { label: 'Products', href: '/products' },
            { label: 'Cart', href: '/products' },
            { label: 'Checkout' },
          ]}
        />

        <div className="max-w-3xl mx-auto space-y-6">
          <div className="blade-card p-6 sm:p-8 bg-[#141414] border border-[#27272A]">
            {/* Header */}
            <div className="flex items-center gap-3 mb-6 pb-6 border-b border-[#27272A]">
              <div className="p-3 bg-[#1E1E1E] text-blade-primary-accent rounded-md shrink-0 border border-[#27272A]">
                <ShieldCheck className="w-6 h-6" />
              </div>
              <div>
                <h1 className="text-xl sm:text-2xl font-bold tracking-tight text-blade-text-primary">Review &amp; Checkout</h1>
                <p className="text-xs text-blade-text-muted mt-0.5">
                  Multi-item settlement verified by Agentic Commerce Policy Gating Engine
                </p>
              </div>
            </div>

            <div className="space-y-6">
              {/* High-Ticket Tranche Settlement Notice */}
              {trancheSchedule && trancheSchedule.is_multi_tranche && (
                <div className="p-4 bg-[#1E1E1E] border border-[#27272A] rounded-md space-y-3">
                  <div className="flex items-start justify-between gap-2">
                    <div className="flex items-center gap-2">
                      <div className="w-7 h-7 rounded bg-[#1E1E1E] flex items-center justify-center text-indigo-300 border border-[#27272A]">
                        <Layers className="w-4 h-4" />
                      </div>
                      <div>
                        <h4 className="text-xs font-bold text-indigo-200 flex items-center gap-1.5">
                          High-Ticket Multi-Tranche Settlement Active
                          <span className="px-1.5 py-0.2 bg-[#1E1E1E] text-indigo-200 border border-[#27272A] rounded text-[10px] font-mono">
                            {trancheSchedule.tranche_count} Milestones
                          </span>
                        </h4>
                        <p className="text-[11px] text-indigo-300">
                          Order exceeds the Razorpay test-mode gateway ceiling (₹40,000). Split into balanced tranches.
                        </p>
                      </div>
                    </div>
                    <button
                      type="button"
                      onClick={() => setIsTrancheExpanded(!isTrancheExpanded)}
                      className="text-xs font-mono text-indigo-400 hover:text-indigo-200 flex items-center gap-1 cursor-pointer pt-1"
                    >
                      {isTrancheExpanded ? <ChevronUp className="w-3.5 h-3.5" /> : <ChevronDown className="w-3.5 h-3.5" />}
                      <span>{isTrancheExpanded ? 'Hide' : 'Schedule'}</span>
                    </button>
                  </div>

                  {/* Tranche Progress Bar */}
                  <div className="space-y-1.5 pt-1">
                    <div className="flex items-center justify-between text-[11px] font-mono text-indigo-300">
                      <span>
                        Current: <strong>Tranche {currentTrancheIndex} of {trancheSchedule.tranche_count}</strong>
                      </span>
                      <span className="font-bold">
                        ₹{formatINR(trancheSchedule.tranches[currentTrancheIndex - 1]?.amount_inr || 40000)} / ₹{formatINR(cartTotal)}
                      </span>
                    </div>
                    <div className="w-full bg-[#0A0A0A] h-2 rounded-full overflow-hidden border border-[#27272A]">
                      <div
                        className="bg-indigo-600 h-full rounded-full transition-all duration-300"
                        style={{ width: `${(currentTrancheIndex / trancheSchedule.tranche_count) * 100}%` }}
                      />
                    </div>
                  </div>

                  {/* Expanded Milestone Breakdown */}
                  {isTrancheExpanded && (
                    <div className="pt-2 border-t border-[#27272A] space-y-1.5">
                      {trancheSchedule.tranches.map((t) => (
                        <div
                          key={t.tranche_index}
                          className={`p-2 rounded text-xs font-mono flex items-center justify-between ${
                            t.tranche_index === currentTrancheIndex
                              ? 'bg-[#1E1E1E] border border-indigo-500 font-bold text-indigo-200 '
                              : 'bg-[#0A0A0A] text-indigo-300 border border-[#27272A]'
                          }`}
                        >
                          <div className="flex items-center gap-2">
                            <span className="w-5 h-5 rounded-full bg-[#1E1E1E] text-indigo-300 flex items-center justify-center text-[10px]">
                              {t.tranche_index}
                            </span>
                            <span className="truncate max-w-[280px]">{t.milestone_name}</span>
                          </div>
                          <span className="font-bold">₹{formatINR(t.amount_inr)}</span>
                        </div>
                      ))}
                    </div>
                  )}
                </div>
              )}

              {/* Cart Line Items */}
              <div className="space-y-3">
                <div className="flex items-center justify-between text-xs font-bold text-blade-text-muted uppercase tracking-wider px-1">
                  <span>Order Items ({items.length})</span>
                  <span>Subtotal</span>
                </div>

                <div className="divide-y divide-[#27272A] border border-[#27272A] rounded-md bg-[#1E1E1E] overflow-hidden">
                  {items.map((item) => {
                    const itemUnit = Number(item.negotiatedPrice || item.price_inr);
                    const lineSubtotal = itemUnit * item.quantity;
                    const isNegotiated = Boolean(item.negotiatedPrice && item.negotiatedPrice < item.price_inr);

                    return (
                      <div key={item.id} className="p-4 flex flex-col sm:flex-row sm:items-center justify-between gap-3 bg-[#141414]">
                        <div className="flex-1 min-w-0">
                          <h3 className="font-bold text-sm text-blade-text-primary truncate">{item.title}</h3>
                          <div className="flex items-center gap-2 text-[11px] text-blade-text-muted font-mono mt-0.5">
                            <span>SKU: {item.id}</span>
                            {item.category && (
                              <span className="px-1.5 py-0.2 bg-[#1E1E1E] text-blade-text-muted border border-[#27272A] rounded text-[10px]">
                                {item.category}
                              </span>
                            )}
                            <span className="text-blade-text-primary font-bold tabular-nums">₹{formatINR(itemUnit)} / unit</span>
                            {isNegotiated && (
                              <span className="px-1.5 py-0.2 bg-[#059669] text-white font-bold border-transparent rounded text-[10px] font-semibold">
                                Negotiated Deal
                              </span>
                            )}
                          </div>
                        </div>

                        {/* Inline Stepper & Subtotal */}
                        <div className="flex items-center justify-between sm:justify-end gap-4">
                          <div className="flex items-center gap-1.5 bg-[#1E1E1E] border border-[#27272A] rounded p-1">
                            <button
                              type="button"
                              onClick={() => updateQuantity(item.id, -1)}
                              disabled={item.quantity <= 1}
                              className="w-6 h-6 rounded bg-[#141414] hover:bg-[#27272A] flex items-center justify-center text-blade-text-primary disabled:opacity-40 border border-[#27272A] cursor-pointer transition-colors"
                              aria-label="Decrease quantity"
                            >
                              <Minus className="w-3 h-3" />
                            </button>
                            <span className="w-6 text-center font-mono font-bold text-xs text-blade-text-primary">
                              {item.quantity}
                            </span>
                            <button
                              type="button"
                              onClick={() => updateQuantity(item.id, 1)}
                              className="w-6 h-6 rounded bg-[#141414] hover:bg-[#27272A] flex items-center justify-center text-blade-text-primary border border-[#27272A] cursor-pointer transition-colors"
                              aria-label="Increase quantity"
                            >
                              <Plus className="w-3 h-3" />
                            </button>
                          </div>

                          <span className="font-mono tabular-nums font-bold text-sm text-[#0052FF] min-w-[70px] text-right">
                            ₹{formatINR(lineSubtotal)}
                          </span>

                          <button
                            type="button"
                            onClick={() => removeFromCart(item.id)}
                            className="p-1.5 text-slate-400 hover:text-rose-600 transition-colors rounded cursor-pointer"
                            aria-label={`Remove ${item.title}`}
                          >
                            <Trash2 className="w-4 h-4" />
                          </button>
                        </div>
                      </div>
                    );
                  })}
                </div>
              </div>

              {/* Delivery Destination & Indian Pincode GST Section */}
              <div className="p-4 bg-[#1E1E1E] border border-[#27272A] rounded-md space-y-3">
                <div className="flex items-center justify-between">
                  <div className="flex items-center gap-2 text-xs font-bold text-blade-text-primary">
                    <MapPin className="w-4 h-4 text-blade-primary-accent" />
                    <span>Indian Delivery Pincode &amp; Tax Jurisdiction</span>
                  </div>
                  <span className="text-[10px] font-mono uppercase tracking-wider text-blade-text-muted">
                    GST Rules 2026
                  </span>
                </div>

                <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                  <div>
                    <label className="text-[11px] font-mono text-blade-text-muted block mb-1">
                      Enter 6-Digit Indian Pincode
                    </label>
                    <div className="relative">
                      <input
                        type="text"
                        maxLength={6}
                        value={pincode}
                        onChange={(e) => setPincode(e.target.value.replace(/\D/g, ''))}
                        placeholder="560001"
                        className={`w-full px-3 py-1.5 text-xs font-mono font-bold border rounded-md focus:outline-none transition-colors ${
                          pincodeAnalysis.isValid
                            ? 'border-[#27272A] focus:border-blade-primary-accent bg-[#0A0A0A] text-blade-text-primary'
                            : 'border-[#DC2626] bg-[#1E1E1E] text-[#FAFAFA]'
                        }`}
                      />
                      {pincodeAnalysis.isValid && (
                        <CheckCircle2 className="w-4 h-4 text-emerald-400 absolute right-2.5 top-2" />
                      )}
                    </div>
                  </div>

                  <div className="bg-[#141414] border border-[#27272A] rounded-md p-2.5 flex flex-col justify-between">
                    <div className="flex items-center gap-1.5 text-xs font-semibold text-blade-text-primary">
                      <Truck className="w-3.5 h-3.5 text-blade-text-muted shrink-0" />
                      <span className="truncate">{pincodeAnalysis.stateName}</span>
                    </div>
                    <div className="flex items-center justify-between text-[11px] font-mono text-blade-text-muted mt-1">
                      <span>ETA: {pincodeAnalysis.deliveryEta}</span>
                      <span className="px-1.5 py-0.2 bg-[#1E1E1E] border border-[#27272A] text-blade-text-muted rounded text-[10px] font-bold">
                        {pincodeAnalysis.isIntraState ? 'CGST + SGST' : 'IGST'}
                      </span>
                    </div>
                  </div>
                </div>
              </div>

              {/* Store Credit Wallet Redemption Toggle */}
              {walletBalance > 0 && (
                <div className="p-3.5 bg-[#1E1E1E] border border-[#059669] rounded-md space-y-2">
                  <label className="flex items-center justify-between cursor-pointer">
                    <div className="flex items-center gap-2.5">
                      <input
                        type="checkbox"
                        checked={applyWalletCredit}
                        onChange={(e) => setApplyWalletCredit(e.target.checked)}
                        className="rounded border-[#27272A] text-emerald-500 focus:ring-emerald-500 bg-[#0A0A0A] w-4 h-4 cursor-pointer"
                      />
                      <span className="text-xs font-bold text-[#FAFAFA] font-mono flex items-center gap-1.5">
                        <Wallet className="w-3.5 h-3.5 text-[#059669]" />
                        Apply Store Credit (Available: ₹{formatINR(walletBalance)})
                      </span>
                    </div>
                    <span className="text-xs font-mono font-bold text-emerald-400">
                      {applyWalletCredit ? `-₹${formatINR(Math.min(walletBalance, cartTotal))}` : 'Tap to apply'}
                    </span>
                  </label>
                </div>
              )}

              {/* Financial Breakdown */}
              <div className="bg-[#1E1E1E] border border-[#27272A] rounded-md p-4 space-y-2 font-mono tabular-nums text-xs">
                <div className="flex justify-between items-center text-blade-text-muted">
                  <span>Taxable Base Value (Excl. GST)</span>
                  <span>₹{formatINR(taxBreakdown.taxableBase)}</span>
                </div>

                {taxBreakdown.isIntraState ? (
                  <>
                    <div className="flex justify-between items-center text-blade-text-muted text-[11px]">
                      <span>Intra-State CGST (9.0%)</span>
                      <span>₹{formatINR(taxBreakdown.cgstAmount)}</span>
                    </div>
                    <div className="flex justify-between items-center text-blade-text-muted text-[11px]">
                      <span>Intra-State SGST (9.0%)</span>
                      <span>₹{formatINR(taxBreakdown.sgstAmount)}</span>
                    </div>
                  </>
                ) : (
                  <div className="flex justify-between items-center text-blade-text-muted text-[11px]">
                    <span>Inter-State IGST (18.0%)</span>
                    <span>₹{formatINR(taxBreakdown.igstAmount)}</span>
                  </div>
                )}

                {applyWalletCredit && walletBalance > 0 && (
                  <div className="flex justify-between items-center text-emerald-400 text-xs font-bold pt-1 border-t border-[#27272A]">
                    <span className="flex items-center gap-1">
                      <Wallet className="w-3.5 h-3.5" /> Store Credit Applied:
                    </span>
                    <span>-₹{formatINR(Math.min(walletBalance, cartTotal))}</span>
                  </div>
                )}

                <div className="pt-2 border-t border-[#27272A] flex justify-between items-center text-blade-text-primary font-bold text-base font-sans">
                  <span>Total Payable (GST Included)</span>
                  <span className="font-mono text-blade-text-primary font-black text-lg">
                    ₹{formatINR(Math.max(0, cartTotal - (applyWalletCredit ? Math.min(walletBalance, cartTotal) : 0)))}
                  </span>
                </div>

                {trancheSchedule && trancheSchedule.is_multi_tranche && (
                  <div className="pt-1 text-[11px] font-mono text-indigo-400 flex justify-between items-center">
                    <span>Tranche {currentTrancheIndex} Authorized Now:</span>
                    <span className="font-bold">
                      ₹{formatINR(trancheSchedule.tranches[currentTrancheIndex - 1]?.amount_inr || 40000)}
                    </span>
                  </div>
                )}
              </div>

              {/* Error Notice */}
              {checkoutState === 'error' && (
                <div className="p-4 bg-[#1E1E1E] border border-[#DC2626] rounded-md text-[#FAFAFA] text-xs font-medium flex items-start gap-2">
                  <AlertCircle className="w-4 h-4 shrink-0 text-[#DC2626] mt-0.5" />
                  <span>{errorMsg}</span>
                </div>
              )}

              {/* Interactive Step-Up Challenge Card */}
              {checkoutState === 'gated' && (
                <div className="p-5 bg-[#1E1E1E] border border-[#D97706] rounded-md text-[#FAFAFA] text-xs space-y-4">
                  <div className="flex items-center gap-2 font-bold text-[#FAFAFA] text-sm">
                    <Lock className="w-4 h-4 text-[#D97706] shrink-0" />
                    High-Ticket Security Gating &bull; Step-Up 2FA Challenge
                  </div>
                  <p className="text-[#A1A1AA] leading-relaxed">
                    {gatedReason || 'This order is above your spend limit, so it needs your approval before it goes through.'}
                  </p>

                  <div className="bg-[#141414] p-4 rounded-md border border-[#D97706] space-y-3">
                    <div className="flex items-center justify-between">
                      <label className="font-bold text-blade-text-primary text-xs flex items-center gap-1.5">
                        <KeyRound className="w-3.5 h-3.5 text-amber-400" />
                        Enter 6-Digit Verification OTP
                      </label>
                      <button
                        type="button"
                        disabled={isRequestingOtp}
                        onClick={handleRequestOtp}
                        className="text-xs font-semibold text-blade-primary-accent hover:underline disabled:opacity-50 cursor-pointer"
                      >
                        {isRequestingOtp ? 'Dispatching...' : 'Request OTP'}
                      </button>
                    </div>
                    <div className="flex items-center gap-2">
                      <input
                        type="text"
                        maxLength={6}
                        value={stepUpOtp}
                        onChange={(e) => setStepUpOtp(e.target.value.replace(/\D/g, ''))}
                        placeholder="123456"
                        className="w-36 px-3 py-2 text-sm font-mono font-bold tracking-widest text-center bg-[#0A0A0A] border border-[#27272A] rounded focus:outline-none focus:ring-1 focus:ring-amber-500 text-blade-text-primary"
                      />
                      <button
                        type="button"
                        disabled={isVerifyingOtp || stepUpOtp.length < 6}
                        onClick={handleVerifyOtp}
                        className="flex-1 py-2 px-4 bg-amber-600 hover:bg-amber-700 disabled:opacity-50 text-white font-bold rounded text-xs transition-colors cursor-pointer flex items-center justify-center gap-1.5"
                      >
                        {isVerifyingOtp ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : null}
                        Verify &amp; Authorize
                      </button>
                    </div>
                    {stepUpToken && (
                      <div className="flex items-center gap-1.5 text-emerald-400 text-[11px] font-semibold pt-1">
                        <CheckCircle2 className="w-4 h-4 text-emerald-400" />
                        Step-up 2FA verified. Authorization token active.
                      </div>
                    )}
                  </div>
                </div>
              )}

              {/* Circuit Break Notice */}
              {checkoutState === 'circuit_break' && (
                <div className="p-5 bg-[#1E1E1E] border border-[#DC2626] rounded-md text-[#FAFAFA] text-xs">
                  <div className="flex items-center gap-2 mb-2 font-bold text-[#FAFAFA] text-sm">
                    <ShieldCheck className="w-4 h-4 shrink-0 text-[#DC2626]" />
                    Service Temporarily Unavailable
                  </div>
                  <p className="mb-3 text-[#A1A1AA]">Payment processing is temporarily undergoing maintenance.</p>
                  <div className="bg-[#141414] p-3 rounded border border-[#27272A] text-blade-text-muted">
                    No funds have been deducted. Please try again shortly.
                  </div>
                </div>
              )}

              {/* Processing Loader */}
              {checkoutState === 'processing' && (
                <div className="border border-[#27272A] rounded-md p-6 bg-[#1E1E1E] flex flex-col items-center justify-center gap-3 text-center">
                  <Loader2 className="w-6 h-6 animate-spin text-blade-primary-accent" />
                  <span className="text-xs font-medium text-blade-text-muted">
                    Evaluating cryptographic policy gating and stock allocation...
                  </span>
                </div>
              )}

              {/* Action Buttons */}
              {checkoutState !== 'gated' && checkoutState !== 'circuit_break' && (
                <div className="space-y-3 pt-2">
                  <button
                    aria-label="Proceed to Checkout"
                    onClick={handleAgenticCheckout}
                    disabled={checkoutState === 'processing' || !pincodeAnalysis.isValid}
                    className="w-full py-3.5 blade-btn-primary disabled:opacity-70 text-white font-bold rounded-md flex items-center justify-center gap-2 transition-colors cursor-pointer text-xs font-sans disabled:cursor-not-allowed"
                  >
                    {checkoutState === 'processing' ? (
                      <>
                        <Loader2 className="w-4 h-4 animate-spin" />
                        Evaluating Order Gating...
                      </>
                    ) : trancheSchedule && trancheSchedule.is_multi_tranche ? (
                      <>
                        <CreditCard className="w-4 h-4" />
                        Authorize Tranche {currentTrancheIndex} of {trancheSchedule.tranche_count} (₹
                        {formatINR(trancheSchedule.tranches[currentTrancheIndex - 1]?.amount_inr || 40000)})
                      </>
                    ) : (
                      <>
                        <CreditCard className="w-4 h-4" />
                        Proceed to Checkout (₹{formatINR(cartTotal)})
                      </>
                    )}
                  </button>
                </div>
              )}
            </div>
          </div>
        </div>
      </div>

      {/* Autonomous Settlement Modal */}
      {settlementPayload && (
        <AutonomousSettlementModal
          isOpen={isSettlementModalOpen}
          onClose={() => setIsSettlementModalOpen(false)}
          order={settlementPayload}
          onSuccess={async (paymentId, orderId) => {
            if (trancheSchedule && trancheSchedule.is_multi_tranche) {
              if (currentTrancheIndex < trancheSchedule.tranche_count) {
                toast.success(
                  `Tranche ${currentTrancheIndex} settled! Ready for Tranche ${currentTrancheIndex + 1}.`
                );
                setCurrentTrancheIndex((prev) => prev + 1);
                setIsSettlementModalOpen(false);
                return;
              }
            }
            toast.success(`Order placed successfully! Order Ref: ${orderId}`);
            clearCart();
            setCheckoutState('success');
            router.push('/orders');
          }}
          onFailure={(err) => {
            toast.error(err || 'Settlement pipeline failed');
          }}
        />
      )}
    </div>
  );
}

export default function CheckoutClient() {
  return (
    <Suspense
      fallback={
        <div className="min-h-screen bg-blade-canvas-bg flex items-center justify-center">
          <Loader2 className="w-8 h-8 animate-spin text-blade-primary-accent" />
        </div>
      }
    >
      <CheckoutContent />
    </Suspense>
  );
}
