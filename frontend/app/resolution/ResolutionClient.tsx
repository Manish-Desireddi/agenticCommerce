'use client';

import React, { useState, useEffect } from 'react';
import { ShimmerSkeleton } from '@/components/primitives/ShimmerSkeleton';
import Link from 'next/link';
import { useSearchParams, useRouter } from 'next/navigation';
import {
  RotateCcw,
  ShieldAlert,
  AlertTriangle,
  RefreshCw,
  Sliders,
  Clock,
  Activity,
  Calendar,
  CheckCircle2,
  ShoppingBag,
  Info,
  ShieldCheck,
} from 'lucide-react';
import { PageBanner } from '@/components/PageBanner';
import { DecisionBanner } from '@/components/resolution/DecisionBanner';
import { ResolutionAuditLedger } from '@/components/resolution/ResolutionAuditLedger';
import { toast } from 'sonner';
import { authFetch } from '@/utils/authFetch';
import { BreadcrumbNav } from '@/components/BreadcrumbNav';
import { formatINR } from '@/utils/formatters';
import { captureException } from '@/utils/analytics';
import { DarkSelect } from '@/components/primitives/DarkSelect';

interface MatchedPolicy {
  id: string;
  title: string;
  category: string;
  citation: string;
  rule_summary: string;
  confidence_score: number;
}

interface UpsellOption {
  product_id: string;
  title: string;
  category: string;
  price_inr: number;
  original_credit_inr: number;
  net_difference_inr: number;
  description: string;
}

interface EvaluationResult {
  evaluation_id: string;
  order_id: string;
  product_id: string;
  product_title: string;
  original_price_inr: number;
  days_since_delivery: number;
  matched_policy: MatchedPolicy;
  decision: 'APPROVED' | 'CONDITIONAL_OFFER' | 'REJECTED' | 'SETTLED';
  rejection_reason?: string;
  is_already_settled?: boolean;
  settled_action?: string;
  settled_audit_id?: string;
  settled_amount_inr?: number;
  settled_timestamp?: string;
  resolutions: {
    refund: {
      eligible: boolean;
      refund_amount_inr: number;
      restocking_fee_deducted_inr: number;
      method: string;
    };
    replacement?: {
      eligible: boolean;
      product_id: string;
      title: string;
      replacement_fee_inr: number;
    };
    store_credit: {
      eligible: boolean;
      base_amount_inr: number;
      bonus_pct: number;
      total_credit_inr: number;
      voucher_type: string;
    };
    upsell_exchange: {
      eligible: boolean;
      options: UpsellOption[];
    };
  };
  reasoning_summary: string;
  empathic_response?: string;
}

interface AuditRecord {
  audit_id: string;
  timestamp: string;
  order_id: string;
  product_id: string;
  customer_email: string;
  claim_type: string;
  claim_reason: string;
  decision: string;
  action_executed: string;
  financial_amount_inr: number;
  agentic_commerce_reference_id?: string;
  reasoning_summary: string;
  empathic_response?: string;
}

export function formatOrderDisplayId(id: string): string {
  if (!id) return 'ORD-20261112-9A4B1C';
  if (id.startsWith('ORD-')) return id;
  const stripped = id.replace(/^(order_|ord_)/i, '');
  return `ORD-${stripped.slice(0, 10).toUpperCase()}`;
}

function ResolutionLifecyclePanel({
  daysSinceDelivery,
  setDaysSinceDelivery,
  deliveryStatus,
  conditionOpened,
  setConditionOpened,
  category = 'Electronics',
  onSimulateDay,
}: {
  daysSinceDelivery: number;
  setDaysSinceDelivery: (days: number) => void;
  deliveryStatus: string;
  conditionOpened: boolean;
  setConditionOpened: (o: boolean) => void;
  category?: string;
  onSimulateDay?: (days: number) => void;
}) {
  const catLower = (category || '').toLowerCase();
  const isDairy = catLower.includes('dai') || catLower.includes('milk') || catLower.includes('bak') || catLower.includes('bread') || catLower.includes('food') || catLower.includes('ghee');
  const isApparel = !catLower.includes('wearable') && (catLower.includes('app') || catLower.includes('cloth') || catLower.includes('jean') || catLower.includes('fashion'));

  const [isMounted, setIsMounted] = useState(false);
  useEffect(() => {
    setIsMounted(true);
  }, []);

  const simulatedDeliveryDate = new Date(Date.now() - daysSinceDelivery * 24 * 60 * 60 * 1000);
  const formattedDeliveryDate = isMounted
    ? simulatedDeliveryDate.toLocaleDateString('en-IN', {
        day: 'numeric',
        month: 'short',
        year: 'numeric',
        hour: '2-digit',
        minute: '2-digit',
      })
    : 'Working out delivery date...';

  const getActiveStatutoryWindow = (days: number) => {
    if (isDairy) {
      if (days <= 1) {
        return {
          zoneName: 'First 24 hours: Freshness guarantee',
          ruleCode: '24h Freshness Window',
          ruleSummary: 'Full refund or a fresh replacement, no fee',
          badgeColor: 'border-transparent bg-[#059669] text-white font-bold',
          dotColor: 'bg-[#FFFFFF]',
        };
      } else {
        return {
          zoneName: 'Day 2 onwards: Freshness window ended',
          ruleCode: 'Freshness Window Expired',
          ruleSummary: 'The 24-hour window has passed. Food cannot be returned for safety reasons (₹0)',
          badgeColor: 'border-transparent bg-[#DC2626] text-white font-bold',
          dotColor: 'bg-[#FFFFFF]',
        };
      }
    } else if (isApparel) {
      if (days <= 14) {
        return {
          zoneName: 'Days 1-14: Exchange or return window',
          ruleCode: '14-Day Return Window',
          ruleSummary: 'Free exchange or full store credit if unworn or defective',
          badgeColor: 'border-transparent bg-[#059669] text-white font-bold',
          dotColor: 'bg-[#FFFFFF]',
        };
      } else {
        return {
          zoneName: 'Day 15 onwards: Return window ended',
          ruleCode: 'Return Window Expired',
          ruleSummary: 'The 14-day return window has passed. No refund available (₹0)',
          badgeColor: 'border-transparent bg-[#DC2626] text-white font-bold',
          dotColor: 'bg-[#FFFFFF]',
        };
      }
    } else {
      if (days <= 1) {
        return {
          zoneName: 'First 24 hours: Freshness guarantee',
          ruleCode: '24h Freshness Window',
          ruleSummary: 'Full refund or a fresh replacement, no fee',
          badgeColor: 'border-transparent bg-[#059669] text-white font-bold',
          dotColor: 'bg-[#FFFFFF]',
        };
      } else if (days <= 7) {
        return {
          zoneName: 'Days 2-7: Replacement window',
          ruleCode: '7-Day Replacement Window',
          ruleSummary: 'Free replacement or full store credit, no fee',
          badgeColor: 'border-transparent bg-[#0052FF] text-white font-bold',
          dotColor: 'bg-[#FFFFFF]',
        };
      } else if (days <= 10) {
        return {
          zoneName: 'Days 8-10: Grace period',
          ruleCode: '30-Day Trade-In Window',
          ruleSummary: 'Gold members get a free replacement or full store credit',
          badgeColor: 'border-transparent bg-[#059669] text-white font-bold',
          dotColor: 'bg-[#FFFFFF]',
        };
      } else if (days <= 30) {
        return {
          zoneName: 'Days 11-30: Trade-in window',
          ruleCode: '30-Day Trade-In Window',
          ruleSummary: 'Full store credit, or an 85% refund (15% fee for opened items)',
          badgeColor: 'border-transparent bg-[#D97706] text-white font-bold',
          dotColor: 'bg-[#FFFFFF]',
        };
      } else {
        return {
          zoneName: 'Day 31 onwards: Manufacturer warranty',
          ruleCode: '365-Day Manufacturer Warranty',
          ruleSummary: 'Repair or replacement by the manufacturer only (no cash refund)',
          badgeColor: 'border-transparent bg-[#0035A8] text-white font-bold',
          dotColor: 'bg-[#FFFFFF]',
        };
      }
    }
  };

  const activeWindow = getActiveStatutoryWindow(daysSinceDelivery);

  return (
    <div className="bg-[#141414] border border-[#27272A] rounded-xl p-4 sm:p-5 space-y-4">
      <div className="flex flex-col sm:flex-row items-start sm:items-center justify-between gap-3 pb-3 border-b border-[#27272A]">
        <div className="flex items-center gap-2.5">
          <div className="w-8 h-8 rounded-lg bg-[#1E1E1E] border border-[#27272A] flex items-center justify-center text-[#0052FF]">
            <Sliders className="w-4 h-4" />
          </div>
          <div>
            <h3 className="text-xs font-bold font-mono tracking-wide uppercase text-[#FAFAFA]">
              When can I return this?
            </h3>
            <p className="text-[11px] text-[#71717A] font-sans">
              See which return options apply, based on how long ago it was delivered. Drag the slider to try other dates.
            </p>
          </div>
        </div>
        <div className="flex items-center gap-2">
          <span className="px-2.5 py-1 rounded-[5px] text-[11px] font-mono font-bold bg-[#059669] text-white border border-transparent">
            From your order history
          </span>
        </div>
      </div>

      {/* Interactive Delivery Age Scrubber & Presets */}
      <div className="p-3.5 rounded-lg bg-[#0A0A0A] border border-[#27272A] space-y-3">
        <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            <label htmlFor="daysElapsedRange" className="text-xs font-mono font-bold text-[#A1A1AA]">
              Days since delivery:
            </label>
            <span className="text-[11px] font-mono px-2 py-0.5 rounded bg-[#1E1E1E] border border-[#27272A] text-[#0052FF] font-semibold">
              {daysSinceDelivery} day{daysSinceDelivery === 1 ? '' : 's'}
            </span>
          </div>
          <div className="flex items-center gap-1.5 flex-wrap">
            <span className="text-[10px] font-mono text-[#71717A] uppercase">Jump to:</span>
            {[
              { label: 'Day 1', days: 1, desc: 'Fresh or faulty on arrival' },
              { label: 'Day 5', days: 5, desc: 'Replacement' },
              { label: 'Day 15', days: 15, desc: 'Trade-in or credit' },
              { label: 'Day 45', days: 45, desc: 'Manufacturer warranty' },
            ].map((preset) => {
              const isActive = daysSinceDelivery === preset.days;
              return (
                <button
                  key={preset.days}
                  type="button"
                  onClick={() => {
                    setDaysSinceDelivery(preset.days);
                    if (onSimulateDay) onSimulateDay(preset.days);
                  }}
                  className={`text-[11px] font-mono px-2.5 py-1 rounded transition-colors cursor-pointer border ${
                    isActive
                      ? 'bg-[#0052FF] text-[#FFFFFF] border-[#0052FF] font-bold'
                      : 'bg-[#1E1E1E] text-[#A1A1AA] border-[#27272A] hover:bg-[#141414] hover:text-[#FAFAFA]'
                  }`}
                  title={`${preset.label}: ${preset.desc}`}
                >
                  {preset.label}
                </button>
              );
            })}
          </div>
        </div>

        <div className="space-y-1">
          <input
            id="daysElapsedRange"
            type="range"
            min={0}
            max={60}
            step={1}
            value={daysSinceDelivery}
            onChange={(e) => {
              const val = Number(e.target.value);
              setDaysSinceDelivery(val);
              if (onSimulateDay) onSimulateDay(val);
            }}
            className="w-full h-1.5 bg-[#27272A] accent-[#0052FF] rounded-lg appearance-none cursor-pointer focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#0052FF]"
          />
          <div className="flex justify-between text-[11px] font-mono tabular-nums text-[#71717A]">
            <span className="whitespace-nowrap">Day 0<span className="hidden sm:inline"> (delivered)</span></span>
            <span className="whitespace-nowrap">Day 15<span className="hidden sm:inline"> (grace ends)</span></span>
            <span className="whitespace-nowrap">Day 30<span className="hidden sm:inline"> (trade-in ends)</span></span>
            <span className="whitespace-nowrap">Day 60<span className="hidden sm:inline"> (warranty only)</span></span>
          </div>
        </div>
      </div>

      {/* Live Delivery Timestamp & Active Statutory Rule Badge */}
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2.5 p-3 rounded-lg bg-[#0A0A0A] border border-[#27272A]">
        <div className="flex items-center gap-2 text-xs font-mono">
          <Clock className="w-4 h-4 text-[#0052FF] shrink-0" />
          <span className="text-[#71717A]">Delivered:</span>
          <span className="text-[#FAFAFA] font-semibold">{formattedDeliveryDate}</span>
          <span className="text-[11px] text-[#71717A]">({daysSinceDelivery} days ago)</span>
        </div>
        <div className={`px-2.5 py-1 rounded border text-xs font-mono font-semibold flex items-center gap-2 ${activeWindow.badgeColor}`}>
          <span className={`w-2 h-2 rounded-full ${activeWindow.dotColor}`} />
          <span>Day {daysSinceDelivery} &bull; {activeWindow.zoneName}</span>
        </div>
      </div>

      {/* Category-Specific Statutory Guarantee Notice */}
      {isDairy && (
        <div className={`p-3 rounded-lg border text-xs flex items-center justify-between ${
          daysSinceDelivery <= 1
            ? 'border-[#059669] bg-[#1E1E1E] text-[#FAFAFA]'
            : 'border-[#DC2626] bg-[#1E1E1E] text-[#FAFAFA]'
        }`}>
          <div className="flex items-center gap-2">
            {daysSinceDelivery <= 1 ? (
              <CheckCircle2 className="w-4 h-4 text-[#059669] shrink-0" />
            ) : (
              <AlertTriangle className="w-4 h-4 text-[#DC2626] shrink-0" />
            )}
            <span className="font-medium">
              {daysSinceDelivery <= 1
                ? '24-hour freshness guarantee: full refund or store credit, no need to send the item back.'
                : 'The 24-hour window for fresh food has passed. Food cannot be returned for safety reasons (₹0 refund).'}
            </span>
          </div>
        </div>
      )}

      {isApparel && (
        <div className={`p-3 rounded-lg border text-xs flex items-center justify-between ${
          daysSinceDelivery <= 14
            ? 'border-[#059669] bg-[#1E1E1E] text-[#FAFAFA]'
            : 'border-[#DC2626] bg-[#1E1E1E] text-[#FAFAFA]'
        }`}>
          <div className="flex items-center gap-2">
            {daysSinceDelivery <= 14 ? (
              <CheckCircle2 className="w-4 h-4 text-[#059669] shrink-0" />
            ) : (
              <AlertTriangle className="w-4 h-4 text-[#DC2626] shrink-0" />
            )}
            <span className="font-medium">
              {daysSinceDelivery <= 14
                ? '14-day clothing guarantee: free exchange or store credit for fit issues or defects. Tags must still be attached.'
                : 'The 14-day return window has passed. Items past 14 days or with tags removed cannot be returned (₹0 refund).'}
            </span>
          </div>
        </div>
      )}

      {/* Dynamic Color-Coded Timeline Bar */}
      <div className="space-y-2">
        <div className="flex items-center justify-between text-[11px] font-mono">
          <span className="text-[#71717A] uppercase tracking-wider">Active rule:</span>
          <span className="text-[#A1A1AA] text-[10px] truncate max-w-xs sm:max-w-md">{activeWindow.ruleSummary}</span>
        </div>
        {isDairy ? (
          <div className="relative w-full h-3 rounded-full overflow-hidden bg-[#1E1E1E] border border-[#27272A] flex">
            <div
              className={`h-full bg-[#059669] transition-opacity ${daysSinceDelivery <= 1 ? 'opacity-100 ring-1 ring-emerald-300' : 'opacity-40'}`}
              style={{ width: '20%' }}
              title="First 24 hours: full refund"
            />
            <div
              className={`h-full bg-[#DC2626] transition-opacity ${daysSinceDelivery > 1 ? 'opacity-100 ring-1 ring-rose-300' : 'opacity-40'}`}
              style={{ width: '80%' }}
              title="After 24 hours: no returns"
            />
          </div>
        ) : isApparel ? (
          <div className="relative w-full h-3 rounded-full overflow-hidden bg-[#1E1E1E] border border-[#27272A] flex">
            <div
              className={`h-full bg-[#059669] transition-opacity ${daysSinceDelivery <= 14 ? 'opacity-100 ring-1 ring-emerald-300' : 'opacity-40'}`}
              style={{ width: '45%' }}
              title="Days 1-14: free exchange or store credit"
            />
            <div
              className={`h-full bg-[#DC2626] transition-opacity ${daysSinceDelivery > 14 ? 'opacity-100 ring-1 ring-rose-300' : 'opacity-40'}`}
              style={{ width: '55%' }}
              title="Day 15 onwards: no returns"
            />
          </div>
        ) : (
          <div className="relative w-full h-3 rounded-full overflow-hidden bg-[#1E1E1E] border border-[#27272A] flex">
            <div
              className={`h-full bg-[#059669] transition-opacity ${daysSinceDelivery <= 1 ? 'opacity-100 ring-1 ring-emerald-300' : 'opacity-40'}`}
              style={{ width: '15%' }}
              title="Day 1: fresh or faulty on arrival"
            />
            <div
              className={`h-full bg-[#0052FF] transition-opacity ${daysSinceDelivery > 1 && daysSinceDelivery <= 7 ? 'opacity-100 ring-1 ring-blue-300' : 'opacity-40'}`}
              style={{ width: '25%' }}
              title="Days 2-7: replacement"
            />
            <div
              className={`h-full bg-[#D97706] transition-opacity ${daysSinceDelivery > 7 && daysSinceDelivery <= 30 ? 'opacity-100 ring-1 ring-amber-300' : 'opacity-40'}`}
              style={{ width: '30%' }}
              title="Days 8-30: trade-in"
            />
            <div
              className={`h-full bg-[#0035A8] transition-opacity ${daysSinceDelivery > 30 ? 'opacity-100 ring-1 ring-blue-300' : 'opacity-40'}`}
              style={{ width: '30%' }}
              title="Day 31-365: manufacturer warranty"
            />
          </div>
        )}
        <div className={`grid ${isDairy ? 'grid-cols-2' : isApparel ? 'grid-cols-2' : 'grid-cols-2 sm:grid-cols-4'} gap-2 pt-1 text-[10px] font-mono w-full`}>
          {isDairy ? (
            <>
              <span className="px-2 py-0.5 rounded bg-[#1E1E1E] border border-[#059669] text-emerald-400 truncate whitespace-nowrap" title="First 24 hours: full refund">First 24h: full refund</span>
              <span className="px-2 py-0.5 rounded bg-[#1E1E1E] border border-[#DC2626] text-rose-400 truncate whitespace-nowrap" title="After 24 hours: no returns">After 24h: no returns</span>
            </>
          ) : isApparel ? (
            <>
              <span className="px-2 py-0.5 rounded bg-[#1E1E1E] border border-[#059669] text-emerald-400 truncate whitespace-nowrap" title="Days 1-14: free exchange or credit">Days 1-14: exchange</span>
              <span className="px-2 py-0.5 rounded bg-[#1E1E1E] border border-[#DC2626] text-rose-400 truncate whitespace-nowrap" title="After 14 days: no returns">After 14 days: none</span>
            </>
          ) : (
            <>
              <span className="px-2 py-0.5 rounded bg-[#1E1E1E] border border-[#059669] text-emerald-400 truncate whitespace-nowrap" title="Day 1: fresh or faulty on arrival">Day 1: faulty</span>
              <span className="px-2 py-0.5 rounded bg-[#1E1E1E] border border-[#0052FF] text-blue-400 truncate whitespace-nowrap" title="Days 2-7: replacement">Days 2-7: replace</span>
              <span className="px-2 py-0.5 rounded bg-[#1E1E1E] border border-[#D97706] text-amber-400 truncate whitespace-nowrap" title="Days 8-30: trade-in">Days 8-30: trade-in</span>
              <span className="px-2 py-0.5 rounded bg-[#1E1E1E] border border-[#0035A8] text-[#0052FF] truncate whitespace-nowrap" title="Day 31-365: manufacturer warranty">Day 31+: warranty</span>
            </>
          )}
        </div>
      </div>
    </div>
  );
}

function OrderLookupPanel({
  purchasedOrders,
  selectedOrderRef,
  onSelectOrder,
  orderId,
  productId,
  setProductId,
  orderItems,
  isLoadingOrders,
  isLoadingItems,
  daysSinceDelivery,
  deliveryStatus,
}: {
  purchasedOrders: any[];
  selectedOrderRef: string;
  onSelectOrder: (refId: string) => void;
  orderId: string;
  productId: string;
  setProductId: (id: string) => void;
  orderItems: { product_id: string; name: string; price_inr: number }[];
  isLoadingOrders: boolean;
  isLoadingItems: boolean;
  daysSinceDelivery: number;
  deliveryStatus?: string;
}) {
  const activeOrder = purchasedOrders.find((o) => (o.order_id || o.id || o.audit_id) === selectedOrderRef) || purchasedOrders[0];

  return (
    <div className="space-y-4">
      <div className="space-y-1.5">
        <label className="text-xs font-bold text-[#71717A] block font-mono">
          Choose an order:
        </label>
        {isLoadingOrders ? (
          <div className="skeleton-shimmer h-9 w-full rounded-[5px]" />
        ) : purchasedOrders.length > 0 ? (
          <DarkSelect
            ariaLabel="Choose an order"
            value={selectedOrderRef || ''}
            onChange={(val) => onSelectOrder(val)}
            placeholder="Choose an order..."
            options={purchasedOrders.map((o) => {
              const rawOid = o.order_id || o.id || o.audit_id;
              const displayOid = formatOrderDisplayId(rawOid);
              const amt = Number(o.amount_inr || o.financial_amount_inr || 0);
              const title = o.title || o.product_title || o.user_intent?.substring(0, 30) || o.product_id || 'Settled Order';
              const isSettled = o.is_settled || Boolean(o.resolution_status && String(o.resolution_status).startsWith('RESOLVED_'));
              const settledAction = o.settled_action || (o.resolution_status ? String(o.resolution_status).replace('RESOLVED_', '') : 'SETTLED');
              return {
                value: rawOid,
                label: `${displayOid} • ₹${formatINR(amt)} (${title})${isSettled ? ` [Resolved: ${settledAction}]` : ''}`,
              };
            })}
          />
        ) : (
          <div className="p-2.5 rounded-[5px] bg-[#1E1E1E] border border-[#27272A] text-[11px] font-mono text-[#71717A]">
            You have no delivered orders yet. Place an order from the store first.
          </div>
        )}
      </div>

      {orderItems.length > 1 && (
        <div className="space-y-1.5">
          <label className="text-xs font-bold text-[#71717A] block font-mono">
            Choose an item:
          </label>
          {isLoadingItems ? (
            <div className="skeleton-shimmer h-9 w-full rounded-[5px]" />
          ) : (
            <DarkSelect
              ariaLabel="Choose an item"
              value={productId}
              onChange={(val) => setProductId(val)}
              placeholder="Select item..."
              options={orderItems.map((item) => ({
                value: item.product_id,
                label: `${item.name} (₹${formatINR(item.price_inr)})`,
              }))}
            />
          )}
        </div>
      )}

      {/* Verified Delivery Age Badge */}
      <div className="p-3 rounded-lg border border-[#27272A] bg-[#1E1E1E] flex items-center justify-between text-xs">
        <div className="flex items-center gap-2">
          <Clock className="w-3.5 h-3.5 text-[#0052FF]" />
          <span className="font-semibold text-[#A1A1AA]">Delivery Status:</span>
        </div>
        <span className="font-mono font-bold text-white bg-[#059669] border border-transparent px-2 py-0.5 rounded text-[11px]">
          {deliveryStatus && deliveryStatus !== 'DELIVERED'
            ? `${deliveryStatus.replace(/_/g, ' ')} • claims open once delivered`
            : `Delivered ${daysSinceDelivery} day(s) ago • from your order history`}
        </span>
      </div>
    </div>
  );
}

function ClaimSubmissionForm({
  claimReason,
  setClaimReason,
  claimReasonError,
  setClaimReasonError,
  isEvaluating,
  onEvaluateClaim,
  productId,
  orderItems,
}: {
  claimReason: string;
  setClaimReason: (val: string) => void;
  claimReasonError: string | null;
  setClaimReasonError: (val: string | null) => void;
  isEvaluating: boolean;
  onEvaluateClaim: () => void;
  productId?: string;
  orderItems?: { product_id: string; name: string; price_inr: number }[];
}) {
  const pName = orderItems?.[0]?.name?.toLowerCase() || '';
  const pId = (productId || '').toLowerCase();
  const isDairy = pId.includes('dai') || pId.includes('milk') || pId.includes('bak') || pName.includes('milk') || pName.includes('dairy') || pName.includes('curd') || pName.includes('paneer') || pName.includes('ghee') || pName.includes('bread') || pName.includes('bakery');
  const isApparel = pId.includes('app') || pId.includes('jean') || pId.includes('cloth') || pName.includes('jean') || pName.includes('shirt') || pName.includes('apparel') || pName.includes('denim');

  const placeholderText = isDairy
    ? "Describe the problem (e.g., 'The seal was broken or it arrived spoiled')..."
    : isApparel
    ? "Describe the problem (e.g., 'Wrong size or the stitching came apart')..."
    : "Describe the problem (e.g., 'It will not turn on')...";

  const presets = isDairy
    ? [
        "Package seal leaked or item arrived spoiled",
        "Seal broken on arrival",
        "Spoiled / sour within 24h"
      ]
    : isApparel
    ? [
        "Size exchange or seam stitching issue",
        "Fabric torn near the pocket zip",
        "Wrong size delivered, fits too loose"
      ]
    : [
        "Item not powering on or hardware defect out of box",
        "Screen flickers or shows lines",
        "Stopped working after a few days"
      ];

  return (
    <div className="space-y-4">
      <div className="space-y-1">
        <div className="flex justify-between items-center">
          <label className="text-xs font-semibold text-[#A1A1AA]">
            Reason for Return or Claim <span className="text-rose-400 font-bold">*</span>
          </label>
          {claimReasonError && (
            <span className="text-[10px] text-rose-400 font-bold font-mono">Required</span>
          )}
        </div>
        <textarea
          rows={3}
          value={claimReason}
          onChange={(e) => {
            setClaimReason(e.target.value);
            if (claimReasonError && e.target.value.trim()) {
              setClaimReasonError(null);
            }
          }}
          placeholder={placeholderText}
          className={`w-full text-xs p-2.5 border rounded-[5px] transition-colors focus:outline-none bg-[#1E1E1E] text-[#FAFAFA] placeholder-[#71717A] resize-none ${
            claimReasonError
              ? 'border-rose-500 focus:border-rose-400 bg-[#1E1E1E]'
              : 'border-[#27272A] focus:border-[#0052FF]'
          }`}
        />
        {claimReasonError && (
          <p className="text-[11px] text-rose-400 font-sans flex items-center gap-1.5 pt-0.5">
            <AlertTriangle className="w-3.5 h-3.5 shrink-0 text-rose-400" />
            <span>{claimReasonError}</span>
          </p>
        )}

        {/* Dynamic Category Quick Presets */}
        <div className="flex flex-wrap gap-1.5 pt-1">
          {presets.map((preset, idx) => (
            <button
              key={idx}
              type="button"
              onClick={() => {
                setClaimReason(preset);
                if (claimReasonError) setClaimReasonError(null);
              }}
              className="text-[10px] font-mono px-2 py-0.5 rounded bg-[#1E1E1E] hover:bg-[#141414] border border-[#27272A] text-[#71717A] hover:text-[#FAFAFA] transition-colors cursor-pointer"
            >
              {preset}
            </button>
          ))}
        </div>
      </div>

      <button
        onClick={onEvaluateClaim}
        disabled={isEvaluating}
        className="w-full bg-[#0052FF] hover:bg-[#0043D1] text-white flex items-center justify-center gap-2 py-2.5 font-bold text-xs rounded-[5px] transition-colors cursor-pointer disabled:opacity-50"
      >
        {isEvaluating ? (
          <>
            <RefreshCw className="w-4 h-4 animate-spin" />
            <span>Checking the return rules...</span>
          </>
        ) : (
          <>
            <ShieldAlert className="w-4 h-4" />
            <span>Check what I can get</span>
          </>
        )}
      </button>
    </div>
  );
}

function ResolutionResultView({
  isEvaluating,
  evaluation,
  isExecuting,
  handleExecuteAction,
  executionResult,
}: {
  isEvaluating: boolean;
  evaluation: EvaluationResult | null;
  isExecuting: boolean;
  handleExecuteAction: (actionType: 'REFUND' | 'STORE_CREDIT' | 'UPSELL_EXCHANGE' | 'REPLACED' | 'RETURNED', productId?: string) => void;
  executionResult: any;
}) {
  if (isEvaluating) {
    return (
      <div className="space-y-4 animate-fade-in h-full min-h-[540px]">
        <div className="bg-[#141414] border border-[#27272A] p-6 rounded-xl space-y-4 h-full min-h-[540px]">
          <div className="flex items-center gap-3">
            <div className="skeleton-shimmer h-8 w-8 rounded-full shrink-0" />
            <div className="flex-1 space-y-2">
              <div className="skeleton-shimmer h-4 w-2/3 rounded-blade-sm" />
              <div className="skeleton-shimmer h-3 w-1/3 rounded-blade-sm" />
            </div>
          </div>
          <div className="skeleton-shimmer h-20 w-full rounded-blade" />
          <div className="grid grid-cols-1 md:grid-cols-4 gap-3">
            <div className="skeleton-shimmer h-32 rounded-blade" />
            <div className="skeleton-shimmer h-32 rounded-blade" />
            <div className="skeleton-shimmer h-32 rounded-blade" />
            <div className="skeleton-shimmer h-32 rounded-blade" />
          </div>
        </div>
      </div>
    );
  }

  return (
    <div className="space-y-4">
      {evaluation && (
        <div className="animate-fade-in">
          <DecisionBanner
            evaluation={evaluation}
            isExecuting={isExecuting}
            handleExecuteAction={handleExecuteAction}
            executionResult={executionResult}
          />
        </div>
      )}

      <div className="bg-[#141414] border border-[#27272A] p-5 sm:p-6 rounded-xl space-y-5 flex flex-col justify-between">
      <div className="space-y-4">
        <div className="flex items-center justify-between border-b border-[#27272A] pb-3">
          <div className="flex items-center gap-2.5">
            <div className="w-8 h-8 rounded-lg bg-[#1E1E1E] border border-[#27272A] flex items-center justify-center text-[#0052FF]">
              <ShieldCheck className="w-4 h-4" />
            </div>
            <div>
              <h3 className="text-xs font-bold font-mono uppercase tracking-wide text-[#FAFAFA]">
                Return &amp; Warranty Rules
              </h3>
              <p className="text-[11px] text-[#71717A]">
                What you can get, depending on how long ago the item was delivered.
              </p>
            </div>
          </div>
          <span className="text-[10px] font-mono px-2 py-0.5 rounded bg-[#1E1E1E] border border-[#27272A] text-emerald-400 font-semibold">
            11 rules
          </span>
        </div>

        <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
          {/* Corridor 1: 24h Freshness & DOA Gate */}
          <div className="p-3.5 rounded-lg bg-[#0A0A0A] border border-[#27272A] space-y-2">
            <div className="flex items-center justify-between">
              <span className="text-[11px] font-mono font-bold text-emerald-400">Day 0-1</span>
              <span className="text-[10px] font-mono px-1.5 py-0.5 rounded bg-[#1E1E1E] border border-[#27272A] text-[#FAFAFA]">
                First 24 hours
              </span>
            </div>
            <h4 className="text-xs font-bold text-[#FAFAFA]">Fresh &amp; Faulty-on-Arrival Guarantee</h4>
            <p className="text-[11px] text-[#71717A] leading-relaxed">
              Full refund or a fresh replacement, with no fee. Covers spoiled food and electronics that are faulty on arrival, with no need to ship the item back.
            </p>
          </div>

          {/* Corridor 2: 7d Technical Replacement */}
          <div className="p-3.5 rounded-lg bg-[#0A0A0A] border border-[#27272A] space-y-2">
            <div className="flex items-center justify-between">
              <span className="text-[11px] font-mono font-bold text-[#0052FF]">Days 2-7</span>
              <span className="text-[10px] font-mono px-1.5 py-0.5 rounded bg-[#1E1E1E] border border-[#27272A] text-[#FAFAFA]">
                Replacement
              </span>
            </div>
            <h4 className="text-xs font-bold text-[#FAFAFA]">Free Replacement</h4>
            <p className="text-[11px] text-[#71717A] leading-relaxed">
              A free replacement or full store credit for manufacturing faults and defects.
            </p>
          </div>

          {/* Corridor 3: 14d Return & Exchange */}
          <div className="p-3.5 rounded-lg bg-[#0A0A0A] border border-[#27272A] space-y-2">
            <div className="flex items-center justify-between">
              <span className="text-[11px] font-mono font-bold text-amber-400">Days 8-30</span>
              <span className="text-[10px] font-mono px-1.5 py-0.5 rounded bg-[#1E1E1E] border border-[#27272A] text-[#FAFAFA]">
                Trade-in
              </span>
            </div>
            <h4 className="text-xs font-bold text-[#FAFAFA]">Trade-In &amp; Used Return</h4>
            <p className="text-[11px] text-[#71717A] leading-relaxed">
              Full store credit, or an 85% cash refund (15% fee if opened). You can also trade up to a better model.
            </p>
          </div>

          {/* Corridor 4: 30d Coverage Window RMA */}
          <div className="p-3.5 rounded-lg bg-[#0A0A0A] border border-[#27272A] space-y-2">
            <div className="flex items-center justify-between">
              <span className="text-[11px] font-mono font-bold text-[#0052FF]">Day 31-365</span>
              <span className="text-[10px] font-mono px-1.5 py-0.5 rounded bg-[#1E1E1E] border border-[#27272A] text-[#FAFAFA]">
                Warranty
              </span>
            </div>
            <h4 className="text-xs font-bold text-[#FAFAFA]">Manufacturer Warranty</h4>
            <p className="text-[11px] text-[#71717A] leading-relaxed">
              Repair or part replacement at an authorised service centre. No cash refund; a replacement is sent once the fault is confirmed.
            </p>
          </div>
        </div>
      </div>

      <div className="p-3 rounded-lg bg-[#0A0A0A] border border-[#27272A] flex items-center gap-3 text-xs text-[#A1A1AA]">
        <Info className="w-4 h-4 text-[#0052FF] shrink-0" />
        <span className="text-[11px] text-[#71717A]">
          Choose an order on the left and describe the problem. We check it against the return rules straight away.
        </span>
      </div>
      </div>
    </div>
  );
}

async function postResolutionApi<T = any>(
  path: string,
  payload: Record<string, unknown>
): Promise<{ ok: boolean; data?: T; detail?: string }> {
  const res = await authFetch(path, {
    method: 'POST',
    body: JSON.stringify(payload),
  });

  const body = await res.json().catch(() => ({}));
  if (res.ok) {
    return { ok: true, data: body as T };
  }
  return { ok: false, detail: body.detail };
}

export function ResolutionClient() {
  const router = useRouter();
  const [purchasedOrders, setPurchasedOrders] = useState<any[]>([]);
  const [selectedOrderRef, setSelectedOrderRef] = useState<string>('');

  const searchParams = useSearchParams();
  const queryOrderId = searchParams ? searchParams.get('order_id') : null;
  const queryProductId = searchParams ? searchParams.get('product_id') : null;

  const [orderId, setOrderId] = useState('');
  const [productId, setProductId] = useState('');
  const [claimReason, setClaimReason] = useState('Item not powering on or hardware defect out of box');
  const [claimReasonError, setClaimReasonError] = useState<string | null>(null);

  // Order lifecycle & condition controls
  const [daysSinceDelivery, setDaysSinceDelivery] = useState(0);
  const [isSimulated, setIsSimulated] = useState(false);
  const [deliveryStatus, setDeliveryStatus] = useState('DELIVERED');
  const [conditionOpened, setConditionOpened] = useState(false);

  const [isLoadingOrders, setIsLoadingOrders] = useState(true);
  const [isLoadingItems, setIsLoadingItems] = useState(false);
  const [isEvaluating, setIsEvaluating] = useState(false);
  const [isExecuting, setIsExecuting] = useState(false);
  const [evaluation, setEvaluation] = useState<EvaluationResult | null>(null);
  const [executionResult, setExecutionResult] = useState<any | null>(null);
  const [auditTrail, setAuditTrail] = useState<AuditRecord[]>([]);
  const [orderItems, setOrderItems] = useState<{ product_id: string; name: string; price_inr: number }[]>([]);

  useEffect(() => {
    if (queryOrderId) {
      setOrderId(queryOrderId);
      setSelectedOrderRef(queryOrderId);
      fetchOrderItems(queryOrderId);
    }
    if (queryProductId) {
      setProductId(queryProductId);
    }
  }, [queryOrderId, queryProductId]);

  // Hydrate from sessionStorage
  useEffect(() => {
    if (typeof window !== 'undefined') {
      try {
        const saved = sessionStorage.getItem('agentic_resolution_state');
        if (saved) {
          const parsed = JSON.parse(saved);
          if (parsed.orderId && !queryOrderId) {
            setOrderId(parsed.orderId);
            setSelectedOrderRef(parsed.orderId);
          }
          if (parsed.productId && !queryProductId) setProductId(parsed.productId);
          if (parsed.claimReason) setClaimReason(parsed.claimReason);
          if (typeof parsed.daysSinceDelivery === 'number') setDaysSinceDelivery(parsed.daysSinceDelivery);
          if (parsed.deliveryStatus) setDeliveryStatus(parsed.deliveryStatus);
          if (typeof parsed.conditionOpened === 'boolean') setConditionOpened(parsed.conditionOpened);
        }
      } catch (e) {
        console.debug('Failed to hydrate resolution state from sessionStorage:', e);
      }
    }
  }, [queryOrderId, queryProductId]);

  // Persist to sessionStorage
  useEffect(() => {
    if (typeof window !== 'undefined') {
      try {
        sessionStorage.setItem('agentic_resolution_state', JSON.stringify({
          orderId,
          productId,
          claimReason,
          daysSinceDelivery,
          deliveryStatus,
          conditionOpened,
        }));
      } catch (e) {
        console.debug('Failed to persist resolution state to sessionStorage:', e);
      }
    }
  }, [orderId, productId, claimReason, daysSinceDelivery, deliveryStatus, conditionOpened]);

  useEffect(() => {
    const pId = (productId || '').toLowerCase();
    const pName = (orderItems?.[0]?.name || '').toLowerCase();
    const isDairy = pId.includes('dai') || pId.includes('milk') || pId.includes('bak') || pName.includes('dairy') || pName.includes('milk') || pName.includes('curd') || pName.includes('paneer') || pName.includes('ghee') || pName.includes('bread') || pName.includes('bakery');
    const isApparel = pId.includes('app') || pId.includes('jean') || pId.includes('cloth') || pName.includes('denim') || pName.includes('jean') || pName.includes('shirt') || pName.includes('apparel');

    if (isDairy) {
      setClaimReason('Package seal leaked or item arrived spoiled');
    } else if (isApparel) {
      setClaimReason('Size exchange or seam stitching issue');
    } else {
      setClaimReason('Item not powering on or hardware defect out of box');
    }
  }, [productId, orderItems, selectedOrderRef]);

  const fetchOrderItems = async (oid: string) => {
    if (!oid) return;
    setIsLoadingItems(true);
    try {
      const res = await authFetch(`/orders/${oid}/items`);
      if (res.ok) {
        const data = await res.json();
        setOrderItems(data);
        if (data.length > 0) {
          setProductId(data[0].product_id);
        }
      } else {
        setOrderItems([]);
      }
    } catch (e) {
      console.warn('Could not fetch order items:', e);
      setOrderItems([]);
    } finally {
      setIsLoadingItems(false);
    }
  };

  const fetchPurchasedOrdersAndAudit = async () => {
    setIsLoadingOrders(true);
    try {
      const combined: any[] = [];
      const seenIds = new Set<string>();

      const settlementMap = new Map<string, any>();
      try {
        const auditRes = await authFetch('/commerce/resolution/audit-trail');
        if (auditRes.ok) {
          const auditData = await auditRes.json();
          const trail = auditData.trail || [];
          setAuditTrail(trail);
          for (const item of trail) {
            if (item.order_id && ['REFUND', 'STORE_CREDIT', 'UPSELL_EXCHANGE', 'REPLACED', 'RETURNED'].includes(item.action_executed)) {
              settlementMap.set(item.order_id, item);
            }
          }
        }
      } catch (auditErr) {
        console.debug('Resolution audit trail fetch skipped:', auditErr);
      }

      try {
        const sqlOrdersRes = await authFetch('/orders');
        if (sqlOrdersRes.ok) {
          const sqlOrders = await sqlOrdersRes.json();
          const list = Array.isArray(sqlOrders) ? sqlOrders : sqlOrders.orders || [];
          for (const ord of list) {
            const oid = ord.order_id || ord.id;
            if (oid && !seenIds.has(oid)) {
              seenIds.add(oid);
              const auditSettlement = settlementMap.get(oid);
              const isSettled = Boolean(
                auditSettlement ||
                (ord.resolution_status && String(ord.resolution_status).startsWith('RESOLVED_'))
              );
              const settledAction = auditSettlement
                ? auditSettlement.action_executed
                : (ord.resolution_status ? String(ord.resolution_status).replace('RESOLVED_', '') : undefined);

              combined.push({
                order_id: oid,
                id: oid,
                product_id: ord.product_id,
                amount_inr: ord.amount_inr,
                title: ord.product_title || ord.product_id || 'Settled Purchase',
                timestamp: ord.order_date || ord.created_at,
                resolution_status: ord.resolution_status,
                is_settled: isSettled,
                settled_action: settledAction,
              });
            }
          }
        }
      } catch (sqlErr) {
        console.debug('Direct SQL orders fetch skipped:', sqlErr);
      }

      setPurchasedOrders(combined);
      if (combined.length > 0 && !selectedOrderRef && !queryOrderId) {
        const top = combined[0];
        const topId = top.order_id || top.id || top.audit_id;
        setSelectedOrderRef(topId);
        setOrderId(topId);
        const resolvedPid = top.product_id || top.sku || (top.items?.[0]?.product_id) || '';
        setProductId(resolvedPid);
        if (top.timestamp) {
          const parsedTime = new Date(top.timestamp).getTime();
          if (!isNaN(parsedTime)) {
            const elapsedDays = Math.max(0, Math.floor((Date.now() - parsedTime) / (1000 * 60 * 60 * 24)));
            setDaysSinceDelivery(elapsedDays);
          }
        }
        fetchOrderItems(topId);
      }
    } catch (e) {
      console.warn('Could not fetch purchased orders and audit trail:', e);
    } finally {
      setIsLoadingOrders(false);
    }
  };

  useEffect(() => {
    fetchPurchasedOrdersAndAudit();
  }, []);

  useEffect(() => {
    if (orderId) {
      fetchOrderItems(orderId);
    }
  }, [orderId]);

  const handleSelectOrder = (refId: string) => {
    setSelectedOrderRef(refId);
    setEvaluation(null);
    setExecutionResult(null);
    setIsSimulated(false);
    const found = purchasedOrders.find((o) => o.audit_id === refId || o.order_id === refId);
    if (found) {
      const targetOrderId = found.order_id || found.audit_id;
      setOrderId(targetOrderId);
      router.replace(`/resolution?order_id=${encodeURIComponent(targetOrderId)}`, { scroll: false });
      const nextPid = found.product_id || found.sku || (found.items?.[0]?.product_id) || '';
      setProductId(nextPid);
      if (found.timestamp) {
        const parsedTime = new Date(found.timestamp).getTime();
        if (!isNaN(parsedTime)) {
          const elapsedDays = Math.max(0, Math.floor((Date.now() - parsedTime) / (1000 * 60 * 60 * 24)));
          setDaysSinceDelivery(elapsedDays);
        } else {
          setDaysSinceDelivery(1);
        }
      }
      fetchOrderItems(targetOrderId);
    }
  };

  const handleEvaluateClaim = async () => {
    if (!claimReason || !claimReason.trim()) {
      setClaimReasonError('Please describe the problem before checking.');
      return;
    }
    setClaimReasonError(null);

    setIsEvaluating(true);
    setExecutionResult(null);
    try {
      const res = await postResolutionApi('/commerce/resolution/evaluate-claim', {
        order_id: orderId || 'order_verified_demo',
        product_id: productId || 'prod_00001',
        claim_reason: claimReason.trim(),
        days_since_delivery: daysSinceDelivery,
        delivery_status: deliveryStatus,
        condition_opened: conditionOpened,
        seal_intact: !conditionOpened,
        simulation_override: isSimulated,
      });

      if (res.ok && res.data) {
        setEvaluation(res.data);
        toast.success('Checked against the return rules.');
      } else {
        toast.error(`Could not check your claim: ${res.detail || 'please try again in a moment.'}`);
      }
    } catch (e: any) {
      console.error('Claim evaluation exception:', e);
      captureException(e, { source: 'ResolutionClient.handleEvaluateClaim', orderId, productId });
      toast.error(`Something went wrong: ${e.message}`);
    } finally {
      setIsEvaluating(false);
    }
  };

  const handleExecuteAction = async (actionType: 'REFUND' | 'STORE_CREDIT' | 'UPSELL_EXCHANGE' | 'REPLACED' | 'RETURNED', exchangeProductId?: string) => {
    if (!evaluation) return;
    setIsExecuting(true);
    try {
      const res = await postResolutionApi('/commerce/resolution/execute-action', {
        order_id: orderId || evaluation.order_id,
        product_id: productId || evaluation.product_id,
        action_type: actionType,
        claim_reason: claimReason.trim(),
        matched_policy_id: evaluation.matched_policy.id,
        exchange_product_id: exchangeProductId,
      });

      if (res.ok) {
        setExecutionResult(res.data);
        toast.success(`Done. Your request has been processed.`);
        if (typeof window !== 'undefined') {
          window.dispatchEvent(new CustomEvent('agentic:audit_updated'));
          window.dispatchEvent(new CustomEvent('agentic:orders_updated'));
        }
        fetchPurchasedOrdersAndAudit();
      } else {
        toast.error(`Could not complete that: ${res.detail || 'please try again in a moment.'}`);
      }
    } catch (e: any) {
      console.error('Execution exception:', e);
      captureException(e, { source: 'ResolutionClient.handleExecuteAction', actionType, orderId });
      toast.error(`Something went wrong: ${e.message}`);
    } finally {
      setIsExecuting(false);
    }
  };

  const pName = orderItems?.[0]?.name?.toLowerCase() || '';
  const pId = (productId || '').toLowerCase();
  const isDairy = pId.includes('dai') || pId.includes('milk') || pId.includes('bak') || pName.includes('milk') || pName.includes('dairy') || pName.includes('curd') || pName.includes('paneer') || pName.includes('ghee') || pName.includes('bread') || pName.includes('bakery');
  const isApparel = !pId.includes('wea') && !pName.includes('earbud') && !pName.includes('watch') && (pId.includes('app') || pId.includes('jean') || pId.includes('cloth') || pName.includes('denim') || pName.includes('jean') || pName.includes('shirt') || pName.includes('apparel'));
  const currentCategory = isDairy ? 'Dairy' : isApparel ? 'Apparel' : 'Electronics';

  const auditSource =
    (evaluation as any)?.agent_judge_evaluation?.audit_source ||
    (evaluation as any)?.audit_source ||
    (auditTrail?.[0] as any)?.audit_source ||
    'deterministic_rubric';

  return (
    <div className="min-h-screen bg-[#0A0A0A] text-[#FAFAFA] flex flex-col font-sans selection:bg-[#0052FF] selection:text-white">
      <div className="flex-1 w-full max-w-[94vw] 2xl:max-w-[1680px] mx-auto px-4 sm:px-8 lg:px-12 py-6 space-y-6">
        <main className="flex-1 flex flex-col gap-6 w-full max-w-full overflow-hidden transition-all duration-300">
          <BreadcrumbNav items={[{ label: 'Returns' }]} />
          <PageBanner
            title="Returns, Refunds &amp; Warranty Desk"
            description="Select a delivered order and describe the issue to check return or refund eligibility."
            badgeText="Returns Help"
            BadgeIcon={ShieldAlert}
            statsLabel="Return rules:"
            statsValue="11 rules"
          />

          {isLoadingOrders ? (
            <div className="bg-[#141414] border border-[#27272A] rounded-xl p-6 space-y-3" aria-busy="true" aria-label="Loading your orders">
              <ShimmerSkeleton variant="text" lines={1} />
              <ShimmerSkeleton variant="card" />
            </div>
          ) : purchasedOrders.length === 0 ? (
            <div className="bg-[#141414] border border-[#27272A] rounded-xl p-12 text-center flex flex-col items-center justify-center gap-4">
              <div className="w-16 h-16 rounded-xl bg-[#1E1E1E] border border-[#27272A] flex items-center justify-center text-[#0052FF]">
                <RotateCcw className="w-8 h-8" />
              </div>
              <div className="max-w-md space-y-1.5">
                <h3 className="text-base font-bold text-[#FAFAFA]">No delivered orders found</h3>
                <p className="text-xs text-[#71717A] leading-relaxed">
                  Place an order from the store first. Returns, replacements and warranty claims open once it is delivered.
                </p>
              </div>
              <Link
                href="/products"
                className="inline-flex items-center gap-2 px-5 py-2.5 rounded-lg bg-[#0052FF] hover:bg-[#0043D1] text-white font-semibold text-xs transition-colors cursor-pointer border border-[#0052FF]"
              >
                <ShoppingBag className="w-4 h-4" />
                <span>Explore Products</span>
              </Link>
            </div>
          ) : (
            <>
              {/* Delivery Timeline & Return Eligibility Panel */}
              <ResolutionLifecyclePanel
                daysSinceDelivery={daysSinceDelivery}
                setDaysSinceDelivery={(d) => {
                  setDaysSinceDelivery(d);
                  setIsSimulated(true);
                }}
                deliveryStatus={deliveryStatus}
                conditionOpened={conditionOpened}
                setConditionOpened={setConditionOpened}
                category={currentCategory}
                onSimulateDay={() => setIsSimulated(true)}
              />

              <div className="grid grid-cols-1 lg:grid-cols-12 gap-6">
                {/* Left Column: Claim Submission & Triage */}
                <div className="lg:col-span-5 space-y-4">
                  <div className="bg-[#141414] border border-[#27272A] p-6 rounded-xl space-y-5">
                    <div className="border-b border-[#27272A] pb-3 space-y-2.5">
                      <div className="flex items-center justify-between">
                        <h2 className="text-sm font-bold text-[#FAFAFA] flex items-center gap-2">
                          <RotateCcw className="w-4 h-4 text-[#0052FF]" /> Return or Claim
                        </h2>
                        <span className="text-[10px] font-mono text-[#71717A]">Step 1</span>
                      </div>
                      <div className="flex flex-wrap items-center justify-between gap-2 pt-1 text-xs">
                        <span className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded font-mono text-[11px] font-bold bg-[#059669] text-white">
                          <Clock className="w-3.5 h-3.5" /> Status: {(deliveryStatus || 'DELIVERED').replace(/_/g, ' ')}
                        </span>
                        <label htmlFor="cardConditionOpened" className="inline-flex items-center gap-2 text-xs font-mono text-[#A1A1AA] cursor-pointer">
                          <input
                            type="checkbox"
                            id="cardConditionOpened"
                            checked={conditionOpened}
                            onChange={(e) => setConditionOpened(e.target.checked)}
                            className="accent-[#0052FF] w-4 h-4 cursor-pointer"
                          />
                          Package was opened
                        </label>
                      </div>
                    </div>

                    <OrderLookupPanel
                      purchasedOrders={purchasedOrders}
                      selectedOrderRef={selectedOrderRef}
                      onSelectOrder={handleSelectOrder}
                      orderId={orderId}
                      productId={productId}
                      setProductId={setProductId}
                      orderItems={orderItems}
                      isLoadingOrders={isLoadingOrders}
                      isLoadingItems={isLoadingItems}
                      daysSinceDelivery={daysSinceDelivery}
                      deliveryStatus={deliveryStatus}
                    />

                    <ClaimSubmissionForm
                      claimReason={claimReason}
                      setClaimReason={setClaimReason}
                      claimReasonError={claimReasonError}
                      setClaimReasonError={setClaimReasonError}
                      isEvaluating={isEvaluating}
                      onEvaluateClaim={handleEvaluateClaim}
                      productId={productId}
                      orderItems={orderItems}
                    />
                  </div>
                </div>

                {/* Right Column: Policy Assessment & Dynamic Actions */}
                <div className="lg:col-span-7 space-y-4">
                  <ResolutionResultView
                    isEvaluating={isEvaluating}
                    evaluation={evaluation}
                    isExecuting={isExecuting}
                    handleExecuteAction={handleExecuteAction}
                    executionResult={executionResult}
                  />
                </div>
              </div>
            </>
          )}

          {/* Bottom Section: past claims */}
          <div className="space-y-3">
            <div className="flex items-center justify-between px-1">
              <div className="flex items-center gap-2">
                <ShieldCheck className="w-4 h-4 text-[#0052FF]" />
                <span className="text-xs font-mono font-bold text-[#FAFAFA] uppercase tracking-wider">
                  Your Past Claims
                </span>
              </div>
              {auditSource === 'deterministic_rubric' && (
                <div className="px-2.5 py-1 rounded border border-transparent bg-[#059669] text-white text-xs font-mono font-bold flex items-center gap-2">
                  <span className="w-2 h-2 rounded-full bg-[#FFFFFF]" />
                  <span>Checked against store rules</span>
                </div>
              )}
            </div>
            <ResolutionAuditLedger
              auditTrail={auditTrail}
              fetchPurchasedOrdersAndAudit={fetchPurchasedOrdersAndAudit}
            />
          </div>
        </main>
      </div>
    </div>
  );
}
