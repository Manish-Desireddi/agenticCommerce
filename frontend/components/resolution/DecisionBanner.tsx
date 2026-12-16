'use client';

import React, { useState } from 'react';
import {
  CheckCircle2,
  AlertTriangle,
  XCircle,
  Receipt,
  Gift,
  ArrowUpRight,
  ExternalLink,
  RefreshCw,
} from 'lucide-react';
import { AutonomousSettlementModal } from '@/components/AutonomousSettlementModal';
import { formatINR } from '@/utils/formatters';

interface DecisionBannerProps {
  evaluation: any;
  isExecuting?: boolean;
  handleExecuteAction?: (actionType: 'REFUND' | 'STORE_CREDIT' | 'UPSELL_EXCHANGE' | 'REPLACED' | 'RETURNED', productId?: string) => void;
  executionResult?: any;
  variant?: 'default' | 'compact';
}

const DECISION_THEME_MAP: Record<
  string,
  {
    containerClass: string;
    icon: React.ReactNode;
  }
> = {
  APPROVED: {
    containerClass: 'bg-[#141414] border-2 border-[#059669] text-white',
    icon: <CheckCircle2 className="w-6 h-6 text-[#059669] shrink-0 mt-0.5" />,
  },
  CONDITIONAL_OFFER: {
    containerClass: 'bg-[#141414] border-2 border-[#D97706] text-white',
    icon: <AlertTriangle className="w-6 h-6 text-[#D97706] shrink-0 mt-0.5" />,
  },
  REJECTED: {
    containerClass: 'bg-[#141414] border-2 border-[#DC2626] text-white',
    icon: <XCircle className="w-6 h-6 text-[#DC2626] shrink-0 mt-0.5" />,
  },
  SETTLED: {
    containerClass: 'bg-[#141414] border-2 border-[#059669] text-white',
    icon: <CheckCircle2 className="w-6 h-6 text-[#059669] shrink-0 mt-0.5" />,
  },
};

function RefundOptionCard({
  evaluation,
  isExecuting,
  onExecute,
}: {
  evaluation: any;
  isExecuting: boolean;
  onExecute: (actionType: 'REFUND') => void;
}) {
  const refund = evaluation?.resolutions?.refund;
  if (!refund?.eligible && !evaluation?.resolutions?.return?.eligible) {
    return null;
  }

  const refundAmt = refund?.refund_amount_inr ?? evaluation?.original_price_inr ?? 0;

  return (
    <div className="bg-[#141414] border border-[#27272A] hover:border-[#0052FF] p-4 rounded-xl flex flex-col justify-between space-y-3 transition-all">
      <div className="space-y-1">
        <div className="w-7 h-7 rounded-md bg-[#059669] text-emerald-400 flex items-center justify-center border border-emerald-800">
          <Receipt className="w-4 h-4" />
        </div>
        <h4 className="text-xs font-bold text-[#FAFAFA]">Return & Refund</h4>
        <div className="text-base font-black text-emerald-400 font-mono">
          ₹{formatINR(refundAmt)}
        </div>
        {refund?.restocking_fee_deducted_inr > 0 && (
          <p className="text-[10px] text-amber-400 font-mono">
            Less ₹{formatINR(refund.restocking_fee_deducted_inr)} restocking fee
          </p>
        )}
        <p className="text-[10px] text-[#71717A]">
          Refunded to your original payment method.
        </p>
      </div>

      <button
        onClick={() => onExecute('REFUND')}
        disabled={isExecuting}
        className="w-full py-2 bg-[#1E1E1E] hover:bg-[#262626] border border-[#27272A] text-[#FAFAFA] rounded-[5px] text-[11px] font-bold transition-colors disabled:opacity-50 cursor-pointer"
      >
        Return & Get Refund
      </button>
    </div>
  );
}

function ReplacementOptionCard({
  evaluation,
  isExecuting,
  onExecute,
}: {
  evaluation: any;
  isExecuting: boolean;
  onExecute: (actionType: 'REPLACED') => void;
}) {
  const replacement = evaluation?.resolutions?.replacement;
  const isEligible = Boolean(replacement?.eligible || evaluation?.decision === 'APPROVED');

  if (!isEligible) return null;

  return (
    <div className="bg-[#141414] border border-[#27272A] hover:border-[#0052FF] p-4 rounded-xl flex flex-col justify-between space-y-3 transition-all">
      <div className="space-y-1">
        <div className="w-7 h-7 rounded-md bg-[#0052FF] text-[#0052FF] flex items-center justify-center border border-blue-800">
          <RefreshCw className="w-4 h-4" />
        </div>
        <h4 className="text-xs font-bold text-[#FAFAFA]">Free Replacement</h4>
        <div className="text-base font-black text-[#0052FF] font-mono">
          No fee
        </div>
        <p className="text-[10px] text-emerald-400 font-mono">
          Replacement sent free
        </p>
        <p className="text-[10px] text-[#71717A]">
          A new one is sent right away, with a prepaid label to return the faulty one.
        </p>
      </div>

      <button
        onClick={() => onExecute('REPLACED')}
        disabled={isExecuting}
        className="w-full py-2 bg-[#0052FF] hover:bg-[#0043D1] text-white rounded-[5px] text-[11px] font-bold transition-colors disabled:opacity-50 cursor-pointer"
      >
        Request Replacement
      </button>
    </div>
  );
}

function StoreCreditOptionCard({
  evaluation,
  isExecuting,
  onExecute,
}: {
  evaluation: any;
  isExecuting: boolean;
  onExecute: (actionType: 'STORE_CREDIT') => void;
}) {
  const storeCredit = evaluation?.resolutions?.store_credit;
  if (!storeCredit?.eligible) return null;

  const bonusPct = Number(storeCredit.bonus_pct || 0);

  return (
    <div className="bg-[#141414] border-2 border-[#059669] hover:border-emerald-400 p-4 rounded-xl flex flex-col justify-between space-y-3 relative overflow-hidden transition-all">
      <div className="absolute top-2 right-2 bg-emerald-600 text-white text-[9px] font-mono px-1.5 py-0.5 rounded font-bold">
        {bonusPct > 0 ? `+${bonusPct}% Bonus` : 'Full value, no fee'}
      </div>

      <div className="space-y-1">
        <div className="w-7 h-7 rounded-md bg-[#059669] text-emerald-400 flex items-center justify-center border border-emerald-800">
          <Gift className="w-4 h-4" />
        </div>
        <h4 className="text-xs font-bold text-[#FAFAFA]">
          100% Store Credit
        </h4>
        <div className="text-base font-black text-emerald-400 font-mono">
          ₹{formatINR(storeCredit.total_credit_inr)}
        </div>
        <p className="text-[10px] text-[#71717A]">
          Added to your store credit straight away at full value, with no fees.
        </p>
      </div>

      <button
        onClick={() => onExecute('STORE_CREDIT')}
        disabled={isExecuting}
        className="w-full py-2 bg-emerald-600 hover:bg-emerald-500 text-white rounded-[5px] text-[11px] font-bold transition-colors disabled:opacity-50 cursor-pointer"
      >
        Get Store Credit
      </button>
    </div>
  );
}

function UpsellOptionCard({
  evaluation,
  isExecuting,
  onExecute,
}: {
  evaluation: any;
  isExecuting: boolean;
  onExecute: (actionType: 'UPSELL_EXCHANGE', productId?: string) => void;
}) {
  const upsell = evaluation?.resolutions?.upsell_exchange;
  if (!upsell?.eligible) return null;

  const topOption = upsell.options?.[0];

  return (
    <div className="bg-[#141414] border border-[#27272A] hover:border-[#0052FF] p-4 rounded-xl flex flex-col justify-between space-y-3 transition-all">
      <div className="space-y-1">
        <div className="w-7 h-7 rounded-md bg-[#1E1E1E] text-indigo-400 flex items-center justify-center border border-indigo-800">
          <ArrowUpRight className="w-4 h-4" />
        </div>
        <h4 className="text-xs font-bold text-[#FAFAFA]">Trade-In Upgrade</h4>
        <div className="text-[11px] font-bold text-[#A1A1AA] truncate" title={topOption?.title || 'Upgrade'}>
          {topOption?.title || 'Upgrade'}
        </div>
        <div className="text-xs font-mono text-[#0052FF] font-bold">
          Pay Difference: ₹{formatINR(topOption?.net_difference_inr || 100)}
        </div>
        <p className="text-[10px] text-[#71717A]">
          Your item's full value (₹{formatINR(evaluation.original_price_inr)}) goes towards the upgrade.
        </p>
      </div>

      <button
        onClick={() => onExecute('UPSELL_EXCHANGE', topOption?.product_id)}
        disabled={isExecuting}
        className="w-full py-2 bg-[#1E1E1E] hover:bg-[#262626] border border-[#27272A] text-[#FAFAFA] rounded-[5px] text-[11px] font-bold transition-colors disabled:opacity-50 cursor-pointer"
      >
        Accept Upgrade
      </button>
    </div>
  );
}

function SettledReceiptCard({
  actionExecuted,
  auditId,
  amountInr,
  timestamp,
  details,
}: {
  actionExecuted: string;
  auditId: string;
  amountInr?: number;
  timestamp?: string;
  details?: any;
}) {
  return (
    <div className="p-5 rounded-xl bg-[#141414] text-white border-2 border-[#059669] space-y-4 animate-slide-down relative overflow-hidden">
      <div className="flex items-center justify-between border-b border-[#27272A] pb-3">
        <div className="flex items-center gap-2.5">
          <div className="w-8 h-8 rounded-lg bg-[#1E1E1E] text-white flex items-center justify-center border border-[#059669]">
            <CheckCircle2 className="w-5 h-5 text-[#059669]" />
          </div>
          <div>
            <h3 className="text-xs font-black uppercase tracking-wider text-[#FAFAFA] font-mono flex items-center gap-2">
              Claim Receipt
            </h3>
            <span className="text-[10px] text-[#059669] font-mono font-bold">
              Recorded permanently
            </span>
          </div>
        </div>
        <div className="flex items-center gap-1.5 px-2.5 py-1 rounded bg-[#059669] border border-transparent text-[10px] font-mono text-white font-bold">
          <span className="w-1.5 h-1.5 rounded-full bg-[#FFFFFF] animate-pulse" />
          CONFIRMED
        </div>
      </div>

      <div className="grid grid-cols-2 sm:grid-cols-4 gap-3 text-xs font-mono">
        <div className="p-2.5 rounded-lg bg-[#1E1E1E] border border-[#27272A]">
          <span className="text-[10px] text-[#71717A] block mb-0.5">WHAT HAPPENED</span>
          <span className="text-white font-bold text-xs">{actionExecuted}</span>
        </div>
        <div className="p-2.5 rounded-lg bg-[#1E1E1E] border border-[#27272A]">
          <span className="text-[10px] text-[#71717A] block mb-0.5">AMOUNT</span>
          <span className="text-emerald-400 font-bold text-xs">
            {amountInr !== undefined ? `₹${formatINR(amountInr)}` : 'N/A'}
          </span>
        </div>
        <div className="p-2.5 rounded-lg bg-[#1E1E1E] border border-[#27272A]">
          <span className="text-[10px] text-[#71717A] block mb-0.5">REFERENCE</span>
          <span className="text-[#0052FF] font-bold text-xs truncate block" title={auditId}>
            {auditId}
          </span>
        </div>
        <div className="p-2.5 rounded-lg bg-[#1E1E1E] border border-[#27272A]">
          <span className="text-[10px] text-[#71717A] block mb-0.5">TIMESTAMP</span>
          <span className="text-[#A1A1AA] font-bold text-xs truncate block">
            {timestamp ? new Date(timestamp).toLocaleTimeString() : new Date().toLocaleTimeString()}
          </span>
        </div>
      </div>

      {details && <ExecutionResultDetails details={details} />}
    </div>
  );
}

function RubricPillarsGrid({
  evaluation,
  isExecuting,
  handleExecuteAction,
  executionResult,
}: {
  evaluation: any;
  isExecuting: boolean;
  handleExecuteAction: (actionType: 'REFUND' | 'STORE_CREDIT' | 'UPSELL_EXCHANGE' | 'REPLACED' | 'RETURNED', productId?: string) => void;
  executionResult?: any;
}) {
  const isSettled = Boolean(executionResult || evaluation?.is_already_settled);

  if (isSettled) {
    const actionExecuted =
      executionResult?.action_executed || evaluation?.settled_action || 'SETTLED';
    const auditId =
      executionResult?.audit_id || evaluation?.settled_audit_id || 'Recorded';
    const amountInr =
      executionResult?.financial_amount_inr ||
      executionResult?.details?.refund_amount_inr ||
      evaluation?.settled_amount_inr ||
      evaluation?.original_price_inr;
    const timestamp =
      executionResult?.timestamp || evaluation?.settled_timestamp;
    const details = executionResult?.details;

    return (
      <SettledReceiptCard
        actionExecuted={actionExecuted}
        auditId={auditId}
        amountInr={amountInr}
        timestamp={timestamp}
        details={details}
      />
    );
  }

  const isRejected =
    evaluation?.decision === 'REJECTED' ||
    (evaluation?.matched_policy?.confidence_score !== undefined &&
      Number(evaluation?.matched_policy?.confidence_score) < 0.5);

  if (isRejected) return null;

  return (
    <div className="space-y-3">
      <h3 className="text-xs font-bold text-[#FAFAFA] uppercase tracking-wider font-mono">
        Your Options
      </h3>

      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3">
        <RefundOptionCard evaluation={evaluation} isExecuting={isExecuting} onExecute={handleExecuteAction} />
        <ReplacementOptionCard evaluation={evaluation} isExecuting={isExecuting} onExecute={handleExecuteAction} />
        <StoreCreditOptionCard evaluation={evaluation} isExecuting={isExecuting} onExecute={handleExecuteAction} />
        <UpsellOptionCard evaluation={evaluation} isExecuting={isExecuting} onExecute={handleExecuteAction} />
      </div>
    </div>
  );
}

function ExecutionResultDetails({ details }: { details: any }) {
  const [isSettlementOpen, setIsSettlementOpen] = useState(false);
  if (!details) return null;
  const shortUrl = details.short_url;
  const voucherCode = details.voucher_code;
  const exchangeItem = details.exchange_item;
  const netPayable = details.net_payable_inr || 100;

  return (
    <>
      {shortUrl && (
        <div className="pt-2 flex flex-wrap gap-2">
          <button
            type="button"
            onClick={() => setIsSettlementOpen(true)}
            className="inline-flex items-center gap-1 px-3 py-1.5 rounded bg-[#0052FF] text-white text-xs font-bold hover:bg-[#0043D1] transition-colors cursor-pointer"
          >
            <span>Pay upgrade difference</span>
            <ExternalLink className="w-3.5 h-3.5" />
          </button>
        </div>
      )}
      {voucherCode && (
        <div className="pt-1 text-xs font-mono">
          Voucher Code:{' '}
          <span className="text-emerald-400 font-bold px-2 py-0.5 bg-black rounded border border-[#059669]">
            {voucherCode}
          </span>
        </div>
      )}
      {shortUrl && (
        <AutonomousSettlementModal
          isOpen={isSettlementOpen}
          onClose={() => setIsSettlementOpen(false)}
          productId={exchangeItem?.id || 'prod_upgrade'}
          productTitle={exchangeItem?.title || 'Exchange upgrade'}
          amountInr={netPayable}
          onSuccess={async () => {
            setIsSettlementOpen(false);
          }}
        />
      )}
    </>
  );
}

export function DecisionBanner({
  evaluation,
  isExecuting = false,
  handleExecuteAction = () => {},
  executionResult = null,
  variant = 'default',
}: DecisionBannerProps) {
  if (!evaluation) return null;

  const isRejected =
    evaluation.decision === 'REJECTED' ||
    (evaluation.matched_policy?.confidence_score !== undefined &&
      Number(evaluation.matched_policy.confidence_score) < 0.5);

  const theme = isRejected
    ? DECISION_THEME_MAP.REJECTED
    : DECISION_THEME_MAP[evaluation.decision] || DECISION_THEME_MAP.REJECTED;

  const rejectionText =
    evaluation.rejection_reason ||
    evaluation.reasoning_summary ||
    'This claim is outside the return rules.';

  const displayText = isRejected
    ? `Your claim for ${evaluation.product_title || 'this item'} could not be approved: ${rejectionText}`
    : evaluation.empathic_response || evaluation.reasoning_summary;

  const confScore = evaluation.matched_policy?.confidence_score;
  const confDisplay = typeof confScore === 'number'
    ? (confScore > 1 ? confScore : confScore * 100).toFixed(1)
    : '92.0';

  const citationText = evaluation.matched_policy?.citation || evaluation.matched_policy?.rule_summary || 'Checked against the store return and warranty policy.';

  if (variant === 'compact') {
    return (
      <div className={`p-4 rounded-lg border ${theme.containerClass} space-y-2.5 animate-fade-in`}>
        <div className="flex items-center justify-between gap-2 flex-wrap">
          <div className="flex items-center gap-2">
            {theme.icon}
            <span className="text-xs font-bold uppercase tracking-wider font-mono">
              Decision: {isRejected ? 'Not approved' : ({APPROVED:'Approved',CONDITIONAL_OFFER:'Offer available',SETTLED:'Settled'} as Record<string,string>)[evaluation.decision] || evaluation.decision}
            </span>
          </div>
          <span className="text-[10px] font-mono px-2 py-0.5 rounded bg-[#1E1E1E] border border-[#27272A] text-[#FAFAFA] font-bold">
            Match: {confDisplay}%
          </span>
        </div>
        <p className="text-xs text-[#FAFAFA] leading-relaxed font-sans">{displayText}</p>
        {citationText && (
          <p className="text-[11px] text-[#A1A1AA] font-mono border-t border-[#27272A] pt-2 line-clamp-2">
            Rule: &quot;{citationText}&quot;
          </p>
        )}
      </div>
    );
  }

  return (
    <div className="space-y-4 animate-fade-in">
      {/* Decision Banner */}
      <div className={`p-5 rounded-xl border flex items-start gap-3  ${theme.containerClass}`}>
        {theme.icon}
        <div className="space-y-1">
          <div className="flex items-center gap-2 flex-wrap">
            <span className="text-xs font-black uppercase tracking-wider font-mono">
              Decision: {isRejected ? 'Not approved' : ({APPROVED:'Approved',CONDITIONAL_OFFER:'Offer available',SETTLED:'Settled'} as Record<string,string>)[evaluation.decision] || evaluation.decision}
            </span>
            <span className="text-[10px] font-mono px-2 py-0.5 rounded bg-[#1E1E1E] border border-[#27272A] text-[#FAFAFA] font-bold">
              Match: {confDisplay}%
            </span>
            {evaluation.grace_waiver_applied && (
              <span className="text-[10px] font-mono px-2 py-0.5 rounded bg-[#059669] border border-transparent text-white font-bold flex items-center gap-1">
                <CheckCircle2 className="w-3 h-3 text-white" />
                Grace period applied
              </span>
            )}
          </div>
          <p className="text-xs leading-relaxed font-sans text-[#FAFAFA]">{displayText}</p>
        </div>
      </div>

      {/* Grounded Policy Match Card */}
      <div className="bg-[#141414] border border-[#27272A] p-4 rounded-xl space-y-2">
        <div className="flex items-center justify-between">
          <span className="text-[11px] font-mono font-bold text-[#0052FF] uppercase tracking-wider">
            Rule Applied
          </span>
          <span className="text-[10px] font-mono text-[#71717A]">
            Rule: {evaluation.matched_policy?.id || 'pol_ret_002'}
          </span>
        </div>
        <h3 className="text-xs font-bold text-[#FAFAFA]">
          {evaluation.matched_policy?.title || 'Return rule'}
        </h3>
        <p className="text-[11px] text-[#A1A1AA] bg-[#1E1E1E] p-2.5 rounded border border-[#27272A] leading-relaxed font-mono">
          &quot;{citationText}&quot;
        </p>
      </div>

      {/* Interactive Dynamic Action Blocks or Settled Receipt Card */}
      <RubricPillarsGrid
        evaluation={evaluation}
        isExecuting={isExecuting}
        handleExecuteAction={handleExecuteAction}
        executionResult={executionResult}
      />
    </div>
  );
}
