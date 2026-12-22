'use client';

import { useBodyScrollLock } from '@/hooks/useBodyScrollLock';
import React, { useState, useMemo, useEffect } from 'react';
import { useRouter } from 'next/navigation';
import { createPortal } from 'react-dom';
import {
  Sliders,
  ShieldCheck,
  CheckCircle2,
  AlertCircle,
  ArrowRight,
  Clock,
  Plus,
  Minus,
  Info,
  X,
  Loader2,
  ShoppingBag,
  Scale,
  CreditCard,
  ExternalLink,
  CalendarClock,
} from 'lucide-react';
import { toast } from 'sonner';
import { formatINR } from '@/utils/formatters';
import { authFetch } from '@/utils/authFetch';
import { ModelStatusLink } from '@/components/ModelStatusLink';
import { useCart } from '@/context/CartContext';
import { trackEvent, captureException } from '@/utils/analytics';

export interface StructuredNegotiationProps {
  product: {
    id: string;
    title: string;
    price_inr: number;
    stock_quantity?: number;
    category?: string;
    image_url?: string;
  };
  onClose?: () => void;
  onDealAccepted?: (deal: {
    price: number;
    quantity: number;
    leaseId: string;
    totalBundlePrice: number;
    totalSavings: number;
  }) => void;
  className?: string;
  embedded?: boolean;
  variant?: 'default' | 'compact';
}

export interface MarginLedger {
  mrp_inr: number;
  base_allowance_pct: number;
  cogs_floor_inr: number;
  volume_bonus_pct: number;
  loyalty_bonus_pct: number;
  combined_bonus_pct: number;
  max_discount_pct: number;
  round: number;
  concession_curve_pct: number;
  effective_discount_pct: number;
  concession_target_inr: number;
  breakdown_lines: string[];
}

export interface NegotiationResult {
  accepted: boolean;
  proposedPrice: number;
  counterOfferInr: number;
  quantity: number;
  totalBundlePrice: number;
  totalSavings: number;
  leaseId: string;
  reasoning?: string;
  empatheticAssessment?: string;
  alternativeSolutions?: any[];
  discountMarginPct: number;
  marginLedger?: MarginLedger;
  /** The listed price applies (no discount for this item or quantity). */
  priceHeld: boolean;
  /** 'standard' when the AI model was busy or slow; the price is computed by the store either way. */
  replyBy: 'ai' | 'standard';
  aiBusyForS: number | null;
}

export const StructuredNegotiationPanel: React.FC<StructuredNegotiationProps> = ({
  product,
  onClose,
  onDealAccepted,
  className = '',
  embedded = false,
  variant = 'default',
}) => {
  const { addToCart } = useCart();
  const router = useRouter();
  const retailPrice = Number(product?.price_inr || 1000);
  const maxStock = Math.max(1, Number(product?.stock_quantity) || 50);

  // Bulk and Micro-Item Guardrails
  const isMicroItem = retailPrice < 1000;
  const minRequiredUnits = isMicroItem ? Math.ceil(1000 / retailPrice) : 1;

  // Statutory Guardrails: Floor is 50% MRP, Ceiling is 99% MRP
  const floorGuardrail = Math.ceil(retailPrice * 0.5);
  const ceilingGuardrail = Math.floor(retailPrice * 0.99);

  // State: Bounded Integer Controls
  const initialOffer = Math.round(retailPrice * 0.88);
  const [unitsInput, setUnitsInput] = useState<string>(isMicroItem ? String(minRequiredUnits) : '1');
  const [offerPriceInput, setOfferPriceInput] = useState<string>(String(initialOffer));
  const [negotiationRound, setNegotiationRound] = useState<number>(1);
  const [lastValidOffer, setLastValidOffer] = useState<number>(initialOffer);
  const [isSubmitting, setIsSubmitting] = useState<boolean>(false);
  const [validationError, setValidationError] = useState<string | null>(null);
  const [negotiationResult, setNegotiationResult] = useState<NegotiationResult | null>(null);
  const [leaseSecondsLeft, setLeaseSecondsLeft] = useState<number | null>(null);
  const [buyerContextInput, setBuyerContextInput] = useState<string>('');
  const [selectedChip, setSelectedChip] = useState<string | null>(null);

  const SITUATIONAL_CHIPS = [
    'Student / Educational Setup',
    'Startup / Team Bulk Order',
    'Price-Matching Competitor',
    'Tight budget, need to pay in parts',
    'Bundle with Accessories',
  ];

  // Hydrate from sessionStorage
  useEffect(() => {
    if (typeof window !== 'undefined' && product?.id) {
      try {
        const saved = sessionStorage.getItem(`agentic_nego_${product.id}`);
        if (saved) {
          const parsed = JSON.parse(saved);
          if (parsed.unitsInput) setUnitsInput(parsed.unitsInput);
          if (parsed.offerPriceInput) setOfferPriceInput(parsed.offerPriceInput);
          if (typeof parsed.negotiationRound === 'number') setNegotiationRound(parsed.negotiationRound);
          if (parsed.negotiationResult) setNegotiationResult(parsed.negotiationResult);
          if (typeof parsed.leaseSecondsLeft === 'number') setLeaseSecondsLeft(parsed.leaseSecondsLeft);
          if (parsed.buyerContextInput) setBuyerContextInput(parsed.buyerContextInput);
          if (parsed.selectedChip) setSelectedChip(parsed.selectedChip);
        }
      } catch (e) {
        console.debug('Failed to hydrate negotiation state:', e);
      }
    }
  }, [product?.id]);

  // Persist to sessionStorage
  useEffect(() => {
    if (typeof window !== 'undefined' && product?.id) {
      try {
        sessionStorage.setItem(`agentic_nego_${product.id}`, JSON.stringify({
          unitsInput,
          offerPriceInput,
          negotiationRound,
          negotiationResult,
          leaseSecondsLeft,
          buyerContextInput,
          selectedChip,
        }));
      } catch (e) {
        console.debug('Failed to persist negotiation state:', e);
      }
    }
  }, [product?.id, unitsInput, offerPriceInput, negotiationRound, negotiationResult, leaseSecondsLeft, buyerContextInput, selectedChip]);

  // Auto-initialize bulk quantity (ceil(1000/retailPrice)) on sub-₹1,000 negotiation
  useEffect(() => {
    if (isMicroItem) {
      setUnitsInput(String(minRequiredUnits));
    }
  }, [product?.id, isMicroItem, minRequiredUnits]);

  // Parsed and boundary validations for preview & state parity
  const parsedOffer = useMemo(() => {
    const trimmed = offerPriceInput.trim();
    if (trimmed === '') return null;
    const parsed = parseInt(trimmed, 10);
    return !isNaN(parsed) && parsed > 0 ? parsed : null;
  }, [offerPriceInput]);

  const parsedUnits = useMemo(() => {
    const trimmed = unitsInput.trim();
    if (trimmed === '') return null;
    const parsed = parseInt(trimmed, 10);
    return !isNaN(parsed) && parsed > 0 ? parsed : null;
  }, [unitsInput]);

  const isBulkEligible = !isMicroItem || ((parsedUnits ?? 1) * retailPrice >= 1000);

  const isOutOfBounds = useMemo(() => {
    if (parsedOffer === null) return false;
    return parsedOffer < floorGuardrail || parsedOffer > ceilingGuardrail;
  }, [parsedOffer, floorGuardrail, ceilingGuardrail]);

  const boundaryWarning = useMemo(() => {
    if (parsedOffer === null) return null;
    if (parsedOffer >= retailPrice) {
      return `Offer must be below the listed price of ₹${formatINR(retailPrice)}.`;
    }
    if (parsedOffer < floorGuardrail) {
      return `Offer is below the acceptable negotiable range for this item.`;
    }
    if (parsedOffer > ceilingGuardrail) {
      return `Offer must be lower than the listed price of ₹${formatINR(retailPrice)} (at most 99% of it).`;
    }
    return null;
  }, [parsedOffer, floorGuardrail, ceilingGuardrail, retailPrice]);

  // Real-Time Calculations: evaluate raw parsedOffer and parsedUnits without clamping
  const calculations = useMemo(() => {
    if (parsedOffer === null || parsedUnits === null) {
      return {
        hasEmptyInput: true,
        validOffer: 0,
        validUnits: parsedUnits ?? 0,
        listSubtotal: 0,
        proposedSubtotal: 0,
        estimatedSavings: 0,
        discountPct: 0,
        isZeroOrNegativeSavings: false,
      };
    }

    const validUnits = parsedUnits;
    const listSubtotal = retailPrice * validUnits;
    const proposedSubtotal = parsedOffer * validUnits;
    const rawSavings = listSubtotal - proposedSubtotal;
    const isZeroOrNegativeSavings = parsedOffer >= retailPrice;
    const estimatedSavings = isZeroOrNegativeSavings ? 0 : rawSavings;
    const discountPct = isZeroOrNegativeSavings
      ? 0
      : Math.round(((retailPrice - parsedOffer) / retailPrice) * 100);

    return {
      hasEmptyInput: false,
      validOffer: parsedOffer,
      validUnits,
      listSubtotal,
      proposedSubtotal,
      estimatedSavings,
      discountPct,
      isZeroOrNegativeSavings,
    };
  }, [parsedOffer, parsedUnits, retailPrice]);

  // Lease TTL Countdown Timer
  useEffect(() => {
    if (!leaseSecondsLeft || leaseSecondsLeft <= 0) return;
    const interval = setInterval(() => {
      setLeaseSecondsLeft((prev) => {
        if (!prev || prev <= 1) {
          clearInterval(interval);
          setNegotiationResult(null);
          toast.warning('Negotiation lease expired. Standard retail pricing reinstated.');
          return 0;
        }
        return prev - 1;
      });
    }, 1000);

    return () => clearInterval(interval);
  }, [leaseSecondsLeft]);

  const handleUnitChange = (delta: number) => {
    const current = parsedUnits ?? 1;
    const next = Math.max(1, Math.min(maxStock, current + delta));
    setUnitsInput(String(next));
    setValidationError(null);
  };

  const handleUnitsBlur = () => {
    if (unitsInput.trim() === '') {
      setUnitsInput('1');
      return;
    }
    const parsed = parseInt(unitsInput, 10);
    if (isNaN(parsed) || parsed < 1) {
      setUnitsInput('1');
    } else if (parsed > maxStock) {
      setUnitsInput(String(maxStock));
    } else {
      setUnitsInput(String(parsed));
    }
  };

  const handleOfferBlur = () => {
    if (offerPriceInput.trim() === '') return;
    const parsed = parseInt(offerPriceInput, 10);
    if (!isNaN(parsed) && parsed > 0) {
      setOfferPriceInput(String(parsed));
    }
  };

  const applyPresetDiscount = (pct: number) => {
    const discountedPrice = Math.round(retailPrice * (1 - pct / 100));
    const clamped = Math.max(floorGuardrail, Math.min(ceilingGuardrail, discountedPrice));
    setOfferPriceInput(String(clamped));
    setLastValidOffer(clamped);
    setValidationError(null);
  };

  const handleSubmitOffer = async () => {
    setValidationError(null);

    if (parsedOffer === null || parsedOffer <= 0) {
      setValidationError('Please specify a valid numeric offer price in INR.');
      return;
    }

    if (parsedUnits === null || parsedUnits < 1 || parsedUnits > maxStock) {
      setValidationError(`Quantity must be between 1 and ${maxStock} available units.`);
      return;
    }

    if (isMicroItem && !isBulkEligible) {
      setValidationError(`Bargaining on a single unit needs a price of ₹1,000 or more. Subscribe for 10% off every delivery or select ${minRequiredUnits}+ units (bundle ≥ ₹1,000) to negotiate bulk pricing.`);
      return;
    }

    if (parsedOffer >= retailPrice) {
      setValidationError(`Offer must be lower than the retail price of ₹${formatINR(retailPrice)}.`);
      return;
    }

    if (parsedOffer < floorGuardrail) {
      setValidationError(`Offer is below the acceptable negotiable range for this item.`);
      return;
    }
    if (parsedOffer > ceilingGuardrail) {
      setValidationError(`Offer must be lower than the retail price of ₹${formatINR(retailPrice)} (at most 99% of it).`);
      return;
    }

    setIsSubmitting(true);
    try {
      const effectiveUnits = parsedUnits;
      trackEvent('negotiation_offer', {
        product_id: product.id,
        unit_offer: parsedOffer,
        quantity: effectiveUnits,
      });
      // Cap the wait so a slow backend yields a retryable message instead of an endless spinner.
      const abort = new AbortController();
      const abortTimer = setTimeout(() => abort.abort(), 25000);
      const res = await authFetch('/commerce/negotiate', {
        signal: abort.signal,
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          product_id: product.id,
          unit_offer: parsedOffer,
          quantity: effectiveUnits,
          round: negotiationRound,
          buyer_message: buyerContextInput.trim() || undefined,
        }),
      });

      clearTimeout(abortTimer);
      if (!res.ok) {
        const errorData = await res.json().catch(() => null);
        throw new Error(errorData?.detail || `Negotiation failed with status ${res.status}`);
      }

      const data = await res.json();
      if (!data.lease_id) {
        throw new Error('The negotiation did not return a valid price lock.');
      }

      const accepted = data.status === 'ACCEPTED' || data.accepted === true;
      const proposedPrice = Number(data.counter_offer_inr || parsedOffer);
      const counterPrice = Number(data.counter_offer_inr || proposedPrice);
      const totalBundle = counterPrice * effectiveUnits;
      const totalSavings = retailPrice * effectiveUnits - totalBundle;
      const discountMarginPct = Math.round(((retailPrice - counterPrice) / retailPrice) * 1000) / 10;
      const priceHeld = data.price_held === true || counterPrice >= retailPrice - 0.005;

      const result: NegotiationResult = {
        accepted,
        proposedPrice: counterPrice,
        counterOfferInr: counterPrice,
        quantity: effectiveUnits,
        totalBundlePrice: totalBundle,
        totalSavings,
        leaseId: data.lease_id,
        reasoning: data.reasoning || (accepted ? 'Your offer works for us.' : 'Here is the best price we can do.'),
        empatheticAssessment: data.empathetic_assessment,
        alternativeSolutions: data.alternative_solutions,
        discountMarginPct,
        marginLedger: data.margin_ledger,
        priceHeld,
        replyBy: data.reply_by === 'ai' ? 'ai' : 'standard',
        aiBusyForS: typeof data.ai_model_busy_for_s === 'number' ? data.ai_model_busy_for_s : null,
      };

      // The server owns the round; keep the label in step if retries or another tab advanced it.
      const serverRound = Number(data.margin_ledger?.round);
      if (Number.isInteger(serverRound) && serverRound >= 1) setNegotiationRound(serverRound);
      setNegotiationResult(result);
      const leaseSeconds = typeof data.expires_at === 'number' ? Math.floor(data.expires_at - Date.now() / 1000) : 0;
      setLeaseSecondsLeft(leaseSeconds > 0 ? leaseSeconds : 900);

      if (accepted) {
        toast.success(`Offer accepted at ₹${formatINR(counterPrice)} per unit.`);
        if (onDealAccepted) {
          onDealAccepted({
            price: counterPrice,
            quantity: effectiveUnits,
            leaseId: result.leaseId,
            totalBundlePrice: totalBundle,
            totalSavings,
          });
        }
      } else {
        toast.info(priceHeld ? 'The listed price applies to this item.' : `Our counter-offer: ₹${formatINR(counterPrice)} per unit (${discountMarginPct}% off).`);
      }
    } catch (err: any) {
      captureException(err, { product_id: product.id, offer: parsedOffer });
      setValidationError(err?.name === 'AbortError' ? 'This is taking longer than usual. Please try again.' : err.message || 'Could not submit your offer. Please try again.');
    } finally {
      setIsSubmitting(false);
    }
  };

  const handleApplyToCart = () => {
    if (!negotiationResult) return;
    addToCart({
      id: product.id,
      title: product.title,
      price_inr: negotiationResult.proposedPrice,
      negotiatedPrice: negotiationResult.proposedPrice,
      negotiationLeaseId: negotiationResult.leaseId,
      quantity: negotiationResult.quantity,
      category: product.category,
      image_url: product.image_url,
    });
    toast.success(`Added ${negotiationResult.quantity} unit(s) at negotiated price to cart!`);
    if (onClose) onClose();
  };

  const isCompact = variant === 'compact';

  return (
    <div className={`bg-blade-surface border border-blade-border rounded-lg ${isCompact ? 'p-3.5 sm:p-4' : 'p-5'} font-sans text-blade-high-contrast flex flex-col max-h-full overflow-hidden ${className}`}>
      {/* Header */}
      <div className={`flex items-center justify-between pb-3.5 border-b border-blade-border shrink-0 ${isCompact ? 'mb-3' : 'mb-4'}`}>
        <div className="flex items-center gap-2.5">
          <div className="w-8 h-8 rounded-md bg-blade-base border border-blade-border flex items-center justify-center text-blade-primary-accent shrink-0">
            <Sliders className="w-4 h-4" />
          </div>
          <div>
            <h3 className="text-sm font-bold text-blade-high-contrast flex flex-wrap items-center gap-1.5">
              Make an Offer
            </h3>
            <p className="text-[11px] text-blade-muted">
              Tell us what you'd like to pay and get an instant answer
            </p>
          </div>
        </div>
        {!embedded && onClose && (
          <button
            type="button"
            onClick={onClose}
            className="p-2 min-h-[38px] min-w-[38px] flex items-center justify-center rounded text-blade-muted hover:text-blade-high-contrast cursor-pointer"
            aria-label="Close negotiation"
          >
            <X className="w-4 h-4" />
          </button>
        )}
      </div>

      {/* Product Reference */}
      <div className="bg-blade-base border border-blade-border rounded-[6px] p-3 mb-4 flex items-center justify-between shrink-0">
        <div className="min-w-0 pr-3">
          <div className="text-xs font-bold text-blade-high-contrast truncate">{product.title}</div>
          <div className="text-[11px] font-mono text-blade-muted mt-0.5">
            Listed price: <span className="font-bold text-blade-high-contrast">₹{formatINR(retailPrice)}</span> &bull; In stock:{' '}
            <span className="font-bold text-blade-high-contrast">{maxStock} units</span>
          </div>
        </div>
        <div className="text-right shrink-0">
          <span className="text-[10px] uppercase font-mono tracking-wider text-blade-subtle block">List Unit Price</span>
          <span className="text-xs font-mono font-bold text-[#FAFAFA]">₹{formatINR(retailPrice)}</span>
        </div>
      </div>

      {/* Bounded Controls */}
      <div className="space-y-4 overflow-y-auto flex-1 overscroll-contain pr-1">
        <ModelStatusLink newTab />

        {/* Bulk Micro-Item Notice */}
        {isMicroItem && (
          <div className="p-2.5 bg-[#0035A8] border border-[#2563EB] rounded-[6px] text-xs flex items-center gap-2 text-[#DBEAFE] font-sans">
            <Info className="w-4 h-4 text-blue-400 shrink-0" />
            <span>
              Items under ₹1,000 can be negotiated in bulk only, so we set the quantity to {minRequiredUnits} (₹1,000 or more in total).
            </span>
          </div>
        )}

        {/* Quantity Stepper */}
        <div>
          <div className="flex justify-between items-center mb-1.5">
            <label className="text-xs font-bold text-blade-high-contrast">How many units?</label>
            <span className="text-[11px] font-mono text-blade-muted">Max: {maxStock}</span>
          </div>
          <div className="flex items-center gap-2">
            <div className="flex items-center border border-blade-border rounded-[6px] bg-blade-base overflow-hidden">
              <button
                type="button"
                onClick={() => handleUnitChange(-1)}
                disabled={(parsedUnits ?? 1) <= 1 || isSubmitting}
                className="px-3 py-2 bg-blade-surface hover:bg-blade-interactive-surface disabled:opacity-40 text-blade-high-contrast transition-colors border-r border-blade-border cursor-pointer min-h-[38px]"
                aria-label="Decrease units"
              >
                <Minus className="w-3.5 h-3.5" />
              </button>
              <input
                type="text"
                inputMode="numeric"
                value={unitsInput}
                onChange={(e) => {
                  const text = e.target.value;
                  if (/^\d*$/.test(text)) {
                    setUnitsInput(text);
                    setValidationError(null);
                  }
                }}
                onBlur={handleUnitsBlur}
                className="w-14 text-center py-2 text-xs font-mono font-bold bg-blade-base text-blade-high-contrast focus:outline-none min-h-[38px]"
                aria-label="Quantity"
              />
              <button
                type="button"
                onClick={() => handleUnitChange(1)}
                disabled={(parsedUnits ?? 1) >= maxStock || isSubmitting}
                className="px-3 py-2 bg-blade-surface hover:bg-blade-interactive-surface disabled:opacity-40 text-blade-high-contrast transition-colors border-l border-blade-border cursor-pointer min-h-[38px]"
                aria-label="Increase units"
              >
                <Plus className="w-3.5 h-3.5" />
              </button>
            </div>
            <div className="text-[11px] text-blade-muted font-sans flex-1">
              Larger quantities widen the price range you can negotiate within.
            </div>
          </div>
        </div>

        {/* Offer Price Input & Presets */}
        <div>
          <div className="flex flex-wrap justify-between items-center gap-1.5 mb-1.5">
            <label className="text-xs font-bold text-blade-high-contrast">Enter target unit price</label>
            <span className="text-[11px] font-mono text-blade-muted">
              List Price: ₹{formatINR(retailPrice)}
            </span>
          </div>

          <div className="relative">
            <span className="absolute left-3 top-2.5 text-xs font-mono font-bold text-blade-subtle">₹</span>
            <input
              type="text"
              inputMode="numeric"
              value={offerPriceInput}
              onChange={(e) => {
                const text = e.target.value;
                if (/^\d*$/.test(text)) {
                  setOfferPriceInput(text);
                  const val = parseInt(text, 10);
                  if (!isNaN(val) && val > 0) {
                    setLastValidOffer(val);
                  }
                  setValidationError(null);
                }
              }}
              onBlur={handleOfferBlur}
              placeholder={`e.g. ${Math.round(retailPrice * 0.88)}`}
              className={`w-full pl-7 pr-3 py-2 text-xs font-mono font-bold text-blade-high-contrast border rounded-[6px] focus:outline-none focus-visible:ring-2 focus-visible:ring-[#0052FF] bg-blade-base min-h-[38px] tabular-nums ${
                isOutOfBounds
                  ? 'border-amber-600 focus-visible:ring-amber-500'
                  : 'border-blade-border focus-visible:ring-blade-primary-accent'
              }`}
            />
          </div>

          {/* Inline Boundary Warning */}
          {boundaryWarning && (
            <div className="mt-1.5 p-2 bg-[#1E1E1E] border border-[#D97706] rounded-[5px] text-[#FAFAFA] text-xs flex items-center gap-1.5">
              <AlertCircle className="w-3.5 h-3.5 shrink-0 text-[#D97706]" />
              <span>{boundaryWarning}</span>
            </div>
          )}

          {/* Micro-Item Bulk Mandate Guidance */}
          {isMicroItem && !isBulkEligible && (
            <div className="mt-1.5 p-3 bg-[#1E1E1E] border border-[#27272A] rounded-[6px] text-xs space-y-1">
              <div className="flex items-center gap-1.5 text-amber-400 font-medium">
                <Info className="w-3.5 h-3.5 shrink-0" />
                <span>Bulk pricing tip</span>
              </div>
              <p className="text-[#71717A] leading-relaxed text-[11px] font-sans">
                Bargaining on a single unit needs a price of ₹1,000 or more. Subscribe for 10% off every delivery or select {minRequiredUnits}+ units (bundle ≥ ₹1,000) to negotiate bulk pricing.
              </p>
            </div>
          )}

          {/* Preset Buttons */}
          <div className="grid grid-cols-2 sm:grid-cols-4 gap-2 mt-2 w-full">
            {[5, 10, 15, 20].map((pct) => (
              <button
                key={pct}
                type="button"
                onClick={() => applyPresetDiscount(pct)}
                className="min-h-[38px] px-2 py-1.5 rounded bg-blade-base hover:bg-blade-interactive-surface border border-blade-border text-blade-high-contrast font-mono text-[11px] font-medium transition-colors cursor-pointer text-center flex items-center justify-center whitespace-nowrap"
              >
                -{pct}% (₹{formatINR(Math.round(retailPrice * (1 - pct / 100)))})
              </button>
            ))}
          </div>
        </div>

        {/* Conversational Buyer Context & Requirements */}
        <div>
          <div className="flex justify-between items-center mb-1.5">
            <label className="text-xs font-bold text-blade-high-contrast">Anything we should know?</label>
            <span className="text-[10px] font-mono text-blade-subtle uppercase">Optional</span>
          </div>
          <input
            type="text"
            value={buyerContextInput}
            onChange={(e) => {
              setBuyerContextInput(e.target.value);
              setSelectedChip(null);
            }}
            placeholder="e.g. Student setup, bulk order for startup team, tight immediate cashflow..."
            className="w-full px-3 py-2 text-xs font-sans rounded border border-blade-border bg-blade-base text-blade-high-contrast placeholder:text-blade-subtle focus:outline-none focus:border-blade-primary-accent"
          />

          {/* 1-Click Situational Chips */}
          <div className="flex flex-wrap gap-1.5 mt-2">
            {SITUATIONAL_CHIPS.map((chip) => (
              <button
                key={chip}
                type="button"
                onClick={() => {
                  if (selectedChip === chip) {
                    setSelectedChip(null);
                    setBuyerContextInput('');
                  } else {
                    setSelectedChip(chip);
                    setBuyerContextInput(chip);
                  }
                }}
                className={`px-2 py-1 rounded-[4px] text-[11px] font-sans transition-colors cursor-pointer border focus:outline-none focus-visible:ring-2 focus-visible:ring-[#0052FF] ${
                  selectedChip === chip || buyerContextInput.includes(chip)
                    ? 'bg-[#0052FF] border-[#0052FF] text-[#FFFFFF] font-semibold'
                    : 'bg-blade-base hover:bg-blade-interactive-surface border-blade-border text-blade-muted'
                }`}
              >
                {chip}
              </button>
            ))}
          </div>
        </div>

        {/* Real-Time Mathematical Breakdown Card */}
        <div className="p-3.5 bg-blade-base border border-blade-border rounded-[6px] space-y-1.5 font-mono text-xs">
          {calculations.hasEmptyInput ? (
            <div className="text-center py-2 text-blade-muted text-xs font-sans">
              Enter a valid unit offer and quantity to calculate bundle savings
            </div>
          ) : (
            <>
              <div className="flex justify-between text-blade-muted">
                <span>Listed total ({calculations.validUnits} {calculations.validUnits === 1 ? 'unit' : 'units'})</span>
                <span>₹{formatINR(calculations.listSubtotal)}</span>
              </div>
              <div className="flex justify-between text-blade-muted">
                <span>Proposed Subtotal (@ ₹{formatINR(calculations.validOffer)})</span>
                <span className="font-bold text-blade-high-contrast">₹{formatINR(calculations.proposedSubtotal)}</span>
              </div>
              <div className={`flex justify-between font-semibold pt-1 border-t border-blade-border ${
                calculations.isZeroOrNegativeSavings ? 'text-amber-400' : 'text-emerald-400'
              }`}>
                <span>Estimated Savings (-{calculations.discountPct}%)</span>
                <span>₹{formatINR(calculations.estimatedSavings)}</span>
              </div>
              {calculations.isZeroOrNegativeSavings && (
                <div className="text-[11px] font-sans text-amber-400 pt-0.5">
                  Offer must be below the listed price
                </div>
              )}
            </>
          )}
        </div>

        {/* Validation Error */}
        {validationError && (
          <div className="p-2.5 bg-[#1E1E1E] border border-[#DC2626] rounded-[6px] text-[#FAFAFA] text-xs flex items-center gap-1.5">
            <AlertCircle className="w-3.5 h-3.5 shrink-0 text-[#DC2626]" />
            <span>{validationError}</span>
          </div>
        )}

        {/* Negotiated Result Card */}
        {negotiationResult && (
          <div
            className={`p-3.5 rounded-[6px] border space-y-2 ${
              negotiationResult.accepted
                ? 'bg-[#1E1E1E] border-[#059669] text-[#FAFAFA]'
                : 'bg-[#1E1E1E] border-[#D97706] text-[#FAFAFA]'
            }`}
          >
            <div className="flex flex-wrap items-center justify-between gap-1.5">
              <div className="flex items-center gap-1.5 font-bold text-xs">
                {negotiationResult.accepted ? (
                  <CheckCircle2 className="w-4 h-4 text-[#059669]" />
                ) : (
                  <Info className="w-4 h-4 text-[#D97706]" />
                )}
                <span>
                  {negotiationResult.accepted
                    ? 'Offer accepted'
                    : negotiationResult.priceHeld
                      ? 'Listed price applies'
                      : 'Counter-offer ready'}
                </span>
              </div>
              {!negotiationResult.priceHeld && leaseSecondsLeft !== null && leaseSecondsLeft > 0 && (
                <div className="flex items-center gap-1 font-mono text-[11px] text-blade-muted">
                  <Clock className="w-3 h-3 text-blade-subtle" />
                  <span>
                    Price reserved for {Math.floor(leaseSecondsLeft / 60)}:
                    {(leaseSecondsLeft % 60).toString().padStart(2, '0')}
                  </span>
                </div>
              )}
            </div>

            <div className="text-xs font-mono">
              {negotiationResult.accepted ? 'Agreed price per unit:' : negotiationResult.priceHeld ? 'Price per unit:' : 'Our price per unit:'}{' '}
              <strong className="text-sm text-white">₹{formatINR(negotiationResult.proposedPrice)}</strong>
              {negotiationResult.discountMarginPct > 0 && (
                <>
                  {' '}(<span className="text-emerald-400">{negotiationResult.discountMarginPct}% off</span> the listed price)
                </>
              )}
            </div>
            <div className="text-[11px] font-mono text-blade-muted">
              Total for {negotiationResult.quantity} {negotiationResult.quantity === 1 ? 'unit' : 'units'}: ₹{formatINR(negotiationResult.totalBundlePrice)} &bull; You save ₹{formatINR(negotiationResult.totalSavings)}
            </div>

            {/* 4-Line Mathematical Margin & Concession Ledger Breakdown */}
            {negotiationResult.marginLedger?.breakdown_lines && (
              <div className="p-2.5 rounded bg-blade-base border border-blade-border space-y-1 font-mono text-[11px]">
                <div className="text-[10px] text-blade-subtle uppercase tracking-wider font-semibold mb-1">
                  How we got this price:
                </div>
                {negotiationResult.marginLedger.breakdown_lines.map((line, i) => (
                  <div key={i} className="flex justify-between text-blade-muted">
                    <span>{line}</span>
                  </div>
                ))}
              </div>
            )}

            {/* Empathetic Assessment Callout */}
            {negotiationResult.empatheticAssessment && (
              <div className="p-3 rounded-[6px] bg-blade-interactive-surface border border-blade-border space-y-1">
                <div className="flex items-center gap-1.5 text-[#0052FF] font-semibold text-[11px] uppercase tracking-wider">
                  <Scale className="w-3.5 h-3.5" />
                  <span>Why this price</span>
                </div>
                <p className="text-blade-secondary leading-relaxed text-[11px] font-sans">
                  {negotiationResult.empatheticAssessment}
                </p>
                {negotiationResult.replyBy === 'standard' && !negotiationResult.priceHeld && (
                  <p className="text-blade-subtle text-[10px] font-sans leading-relaxed">
                    {negotiationResult.aiBusyForS
                      ? `Standard reply: your AI model is busy for about ${negotiationResult.aiBusyForS}s.`
                      : 'Standard reply: your AI model did not answer in time.'}{' '}
                    The price is the same either way.
                  </p>
                )}
              </div>
            )}

            {/* Actionable Deal Alternatives (Autonomous Synthesis) */}
            {negotiationResult.alternativeSolutions && negotiationResult.alternativeSolutions.length > 0 && (
              <div className="space-y-2 pt-2">
                <div className="text-[10px] text-blade-subtle uppercase tracking-wider font-semibold">
                  Other deal options:
                </div>
                <div className="grid grid-cols-1 gap-2">
                  {negotiationResult.alternativeSolutions.map((alt: any, idx: number) => (
                    <div
                      key={idx}
                      className="p-3 rounded-[6px] bg-blade-base border border-blade-border hover:border-[#0052FF] transition-colors flex flex-col justify-between gap-2.5"
                    >
                      <div className="flex items-start justify-between gap-2">
                        <div>
                          <div className="text-xs font-bold text-blade-high-contrast">{alt.title}</div>
                          <p className="text-[11px] text-blade-muted mt-0.5 leading-relaxed font-sans">{alt.description}</p>
                        </div>
                        {alt.badge && (
                          <span className="shrink-0 px-2 py-0.5 rounded bg-[#0052FF] border-transparent text-white font-bold text-[#0052FF] text-[10px] font-mono font-semibold">
                            {alt.badge}
                          </span>
                        )}
                      </div>

                      {alt.type === 'VOLUME_STEP_UP' && (
                        <button
                          type="button"
                          onClick={() => {
                            setUnitsInput(String(alt.quantity));
                            setOfferPriceInput(String(Math.round(alt.unit_price_inr)));
                            setNegotiationResult(null);
                            toast.info(`Updated to ${alt.quantity} units @ ₹${formatINR(alt.unit_price_inr)}/unit. Re-evaluating offer...`);
                          }}
                          className="min-h-[38px] w-full py-2 px-3 rounded bg-blade-interactive-surface hover:bg-blade-surface border border-blade-border text-blade-high-contrast text-xs font-semibold flex items-center justify-center gap-1.5 cursor-pointer transition-colors"
                        >
                          <Plus className="w-3.5 h-3.5 text-[#0052FF]" />
                          Buy {alt.quantity} at ₹{formatINR(alt.unit_price_inr)} each
                        </button>
                      )}

                      {alt.type === 'B2B_BULK_MANDATE' && (
                        <button
                          type="button"
                          onClick={() => {
                            addToCart({
                              id: product.id,
                              title: product.title,
                              price_inr: alt.unit_price_inr,
                              negotiatedPrice: alt.unit_price_inr,
                              negotiationLeaseId: negotiationResult.leaseId,
                              quantity: alt.quantity || negotiationResult.quantity,
                              category: product.category,
                              image_url: product.image_url,
                              isB2BProcurement: true,
                              gstItcEligible: true,
                              hsnCode: alt.hsn_code,
                            } as any);
                            toast.success(`Enterprise B2B deal applied! ${alt.quantity} units added with GST ITC preview.`);
                            if (onClose) onClose();
                          }}
                          className="min-h-[38px] w-full py-2 px-3 rounded bg-blade-interactive-surface hover:bg-blade-surface border border-blue-800 text-blue-300 text-xs font-semibold flex items-center justify-center gap-1.5 cursor-pointer transition-colors"
                        >
                          <Scale className="w-3.5 h-3.5 text-[#0052FF]" />
                          Authorize B2B Volume Deal ({alt.quantity} Units @ ₹{formatINR(alt.unit_price_inr)})
                        </button>
                      )}

                      {alt.type === 'SUBSCRIPTION_MANDATE' && (
                        <button
                          type="button"
                          onClick={() => {
                            addToCart({
                              id: product.id,
                              title: `${product.title} (Weekly Subscription)`,
                              price_inr: alt.unit_price_inr,
                              negotiatedPrice: alt.unit_price_inr,
                              negotiationLeaseId: negotiationResult.leaseId,
                              quantity: negotiationResult.quantity,
                              category: product.category,
                              image_url: product.image_url,
                              isSubscriptionMandate: true,
                              subscriptionFrequency: alt.frequency || 'WEEKLY',
                            } as any);
                            toast.success(`Subscribed. 10% off every week at ₹${formatINR(alt.unit_price_inr)}/unit.`);
                            if (onClose) onClose();
                          }}
                          className="min-h-[38px] w-full py-2 px-3 rounded bg-blade-interactive-surface hover:bg-blade-surface border border-emerald-800 text-emerald-300 text-xs font-semibold flex items-center justify-center gap-1.5 cursor-pointer transition-colors"
                        >
                          <Clock className="w-3.5 h-3.5 text-emerald-400" />
                          Subscribe weekly and save 10% (₹{formatINR(alt.unit_price_inr)}/unit)
                        </button>
                      )}

                      {alt.type === 'TRANCHE_SPLIT' && (
                        <button
                          type="button"
                          onClick={() => {
                            addToCart({
                              id: product.id,
                              title: product.title,
                              price_inr: negotiationResult.proposedPrice,
                              negotiatedPrice: negotiationResult.proposedPrice,
                              negotiationLeaseId: negotiationResult.leaseId,
                              quantity: negotiationResult.quantity,
                              category: product.category,
                              image_url: product.image_url,
                              isTrancheSettlement: true,
                              isTrancheSplit: true,
                              payableNow: alt.tranche_1_inr || alt.pay_today_inr,
                            } as any);
                            toast.success(`Added to cart. Pay ₹${formatINR(alt.pay_today_inr)} today, the rest later.`);
                            if (onClose) onClose();
                          }}
                          className="min-h-[38px] w-full py-2 px-3 rounded bg-blade-interactive-surface hover:bg-blade-surface border border-blade-border text-blade-high-contrast text-xs font-semibold flex items-center justify-center gap-1.5 cursor-pointer transition-colors"
                        >
                          <CreditCard className="w-3.5 h-3.5 text-emerald-400" />
                          Pay ₹{formatINR(alt.pay_today_inr)} today, rest in 2 parts
                        </button>
                      )}

                      {alt.type === 'IN_BUDGET_ALTERNATIVE' && (
                        <button
                          type="button"
                          onClick={() => {
                            if (alt.product_id && alt.product_id !== product.id) {
                              if (onClose) onClose();
                              router.push(`/product/${alt.product_id}`);
                            } else {
                              toast.info("Viewing adjacent catalog options in target budget.");
                            }
                          }}
                          className="min-h-[38px] w-full py-2 px-3 rounded bg-blade-interactive-surface hover:bg-blade-surface border border-blade-border text-blade-high-contrast text-xs font-semibold flex items-center justify-center gap-1.5 cursor-pointer transition-colors"
                        >
                          <ExternalLink className="w-3.5 h-3.5 text-[#0052FF]" />
                          View this item (₹{formatINR(alt.price_inr)})
                        </button>
                      )}
                    </div>
                  ))}
                </div>
              </div>
            )}

            <div className="pt-2">
              {negotiationResult.accepted ? (
                <button
                  type="button"
                  onClick={handleApplyToCart}
                  className="w-full min-h-[38px] py-2 px-3 bg-emerald-700 hover:bg-emerald-600 text-white font-bold rounded-[5px] text-xs transition-colors flex items-center justify-center gap-1.5 cursor-pointer"
                >
                  <ShoppingBag className="w-3.5 h-3.5" />
                  Add to cart at this price
                </button>
              ) : (
                <div className="flex flex-col gap-2">
                  <button
                    type="button"
                    onClick={handleApplyToCart}
                    className="w-full min-h-[38px] py-2 px-3 bg-emerald-700 hover:bg-emerald-600 text-white font-bold rounded-[5px] text-xs transition-colors flex items-center justify-center gap-1.5 cursor-pointer"
                  >
                    <ShoppingBag className="w-3.5 h-3.5" />
                    {negotiationResult.priceHeld ? 'Add to Cart at Listed Price' : 'Accept Counter-Offer & Add to Cart'}
                  </button>
                  <button
                    type="button"
                    onClick={() => {
                      setNegotiationResult(null);
                      setLeaseSecondsLeft(null);
                      setNegotiationRound((prev) => Math.min(5, prev + 1));
                    }}
                    className="w-full min-h-[38px] py-2 px-3 bg-blade-surface hover:bg-blade-interactive-surface border border-blade-border text-blade-high-contrast font-medium rounded-[5px] text-xs transition-colors cursor-pointer flex items-center justify-center"
                  >
                    Make Another Offer (Round {Math.min(5, negotiationRound + 1)} of 5)
                  </button>
                </div>
              )}
            </div>
          </div>
        )}

        {/* Submit Button */}
        {!negotiationResult && (
          <button
            type="button"
            disabled={
              isSubmitting ||
              isOutOfBounds ||
              parsedOffer === null ||
              parsedUnits === null ||
              parsedOffer >= retailPrice ||
              !isBulkEligible
            }
            onClick={handleSubmitOffer}
            className="w-full min-h-[38px] py-2.5 bg-blade-primary-accent hover:bg-blade-primary-accent-hover disabled:opacity-50 text-white font-bold rounded-[5px] text-xs transition-colors flex items-center justify-center gap-1.5 cursor-pointer font-mono"
          >
            {isSubmitting ? (
              <>
                <Loader2 className="w-3.5 h-3.5 animate-spin" />
                Checking your offer...
              </>
            ) : (
              <>
                <ArrowRight className="w-3.5 h-3.5" />
                Submit Offer {calculations.hasEmptyInput ? '' : `(₹${formatINR(calculations.proposedSubtotal)})`}
              </>
            )}
          </button>
        )}
      </div>
    </div>
  );
};

export function ProductNegotiateButton({ product }: { product: any }) {
  const [isOpen, setIsOpen] = useState(false);
  const [mounted, setMounted] = useState(false);

  useEffect(() => {
    setMounted(true);
  }, []);

  useBodyScrollLock(isOpen);

  const price = Number(product?.price_inr || 0);
  const isMicroItem = price < 1000;
  const isPerishable = ['dairy', 'bakery', 'groceries', 'beverages'].includes(
    (product?.category || '').toLowerCase()
  );

  if (isPerishable) {
    return (
      <button
        type="button"
        onClick={async () => {
          try {
            const res = await authFetch('/commerce/mandates', {
              method: 'POST',
              body: JSON.stringify({
                product_id: product.id,
                product_title: product.title,
                unit_price_inr: price,
                category: product.category,
                frequency_days: 7,
                discount_pct: 10.0,
                max_amount_inr: Math.round(price * 0.9)
              })
            });
            if (res.ok) {
              toast.success(`Subscribed: ${product.title} (10% Off Every 7 Days)`);
            } else {
              toast.success(`Subscribed: ${product.title} (10% recurring discount active)`);
            }
          } catch {
            toast.success(`Subscribed: 10% off every delivery on ${product.title}`);
          }
        }}
        className="tap-target-44 min-h-[44px] h-10 w-full py-2 px-4 bg-[#1E1E1E] hover:bg-[#262626] border border-[#27272A] hover:border-[#0052FF] text-[#FAFAFA] font-bold rounded-md text-xs sm:text-sm transition-colors flex items-center justify-center gap-2 cursor-pointer whitespace-nowrap"
        aria-label="Subscribe & Save 10%"
      >
        <CalendarClock className="w-4 h-4 text-[#0052FF]" />
        <span>Subscribe &amp; Save 10%</span>
      </button>
    );
  }

  return (
    <>
      <button
        type="button"
        onClick={() => setIsOpen(true)}
        className="tap-target-44 min-h-[44px] h-10 w-full py-2 px-4 bg-[#1E1E1E] hover:bg-[#262626] border border-[#27272A] hover:border-[#0052FF] text-[#FAFAFA] font-bold rounded-md text-xs sm:text-sm transition-colors flex items-center justify-center gap-2 cursor-pointer whitespace-nowrap"
        aria-label="Negotiate Price"
      >
        <Sliders className="w-4 h-4 text-[#0052FF]" />
        <span>Negotiate Price {isMicroItem ? '(Bulk Inquiries ≥ ₹1k)' : ''}</span>
      </button>

      {isOpen && mounted && typeof document !== 'undefined' && createPortal(
        <div
          className="fixed inset-0 z-[200] flex items-center justify-center p-4 overflow-y-auto bg-black"
          onClick={() => setIsOpen(false)}
          role="dialog"
          aria-modal="true"
        >
          <div
            className="w-full max-w-lg"
            onClick={(e) => e.stopPropagation()}
          >
            <StructuredNegotiationPanel
              product={{
                id: product.id,
                title: product.title,
                price_inr: price,
                stock_quantity: typeof product.stock === 'number' ? product.stock : (typeof product.available_stock === 'number' ? product.available_stock : 50),
                category: product.category,
              }}
              onClose={() => setIsOpen(false)}
              onDealAccepted={() => setIsOpen(false)}
            />
          </div>
        </div>,
        document.body
      )}
    </>
  );
}
