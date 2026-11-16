'use client';

import React from 'react';
import { Receipt, RefreshCw } from 'lucide-react';
import { formatINR } from '@/utils/formatters';

interface ResolutionAuditLedgerProps {
  auditTrail: any[];
  fetchPurchasedOrdersAndAudit: () => void;
  variant?: 'default' | 'compact';
}

const formatTimestamp = (ts: any): string => {
  if (!ts) return 'N/A';
  try {
    const d = new Date(ts);
    return isNaN(d.getTime()) ? String(ts).slice(0, 19) : d.toLocaleString('en-IN', { dateStyle: 'short', timeStyle: 'short' });
  } catch {
    return String(ts).slice(0, 19);
  }
};

export function ResolutionAuditLedger({
  auditTrail,
  fetchPurchasedOrdersAndAudit,
  variant = 'default',
}: ResolutionAuditLedgerProps) {
  const isCompact = variant === 'compact';
  const filteredTrail = (auditTrail || []).filter(
    (rec) =>
      rec &&
      rec.action_executed !== 'WEBHOOK_SETTLEMENT' &&
      rec.action !== 'razorpay_webhook_settlement' &&
      rec.action !== 'checkout_intent_evaluation' &&
      rec.action !== 'gated_checkout_registration'
  );

  return (
    <div className={`bg-[#141414] border border-[#27272A] ${isCompact ? 'p-3.5 sm:p-4 rounded-lg' : 'p-4 sm:p-6 rounded-xl'} space-y-4 w-full min-w-0`}>
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2 border-b border-[#27272A] pb-3">
        <div className="flex flex-col gap-1">
          <div className="flex items-center gap-2">
            <Receipt className="w-4 h-4 text-[#0052FF]" />
            <h2 className="text-xs font-bold text-[#FAFAFA] uppercase tracking-wider font-mono">
              Resolution Ledger ({filteredTrail.length} Records)
            </h2>
          </div>
          <p className="text-[11px] text-[#71717A] font-sans italic sm:ml-6">
            A chronological record of verified claims, policy evaluations, and settled refunds.
          </p>
        </div>
        <button
          onClick={fetchPurchasedOrdersAndAudit}
          className="text-xs font-mono text-[#0052FF] hover:text-[#0043D1] hover:underline flex items-center gap-1 cursor-pointer self-start sm:self-auto"
        >
          <RefreshCw className="w-3 h-3" /> Refresh
        </button>
      </div>

      {filteredTrail.length === 0 ? (
        <div className="py-6 text-center text-[#71717A] font-sans text-xs">
          No resolution records logged yet. Evaluate and execute a claim above to record transactions.
        </div>
      ) : (
        <div className="w-full min-w-0">
          {/* Desktop Table View (>= 768px) */}
          <div className="hidden md:block w-full overflow-x-hidden">
            <table className="w-full table-fixed text-left text-xs font-mono">
              <thead>
                <tr className="border-b border-[#27272A] text-[#71717A] text-[10px] uppercase">
                  <th className="pb-2 w-[16%]">Date</th>
                  <th className="pb-2 w-[18%]">Order Reference</th>
                  <th className="pb-2 w-[24%]">Claim Reason</th>
                  <th className="pb-2 w-[12%]">Decision</th>
                  <th className="pb-2 w-[12%]">Action</th>
                  <th className="pb-2 w-[18%] text-right">Amount (₹)</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-[#27272A] text-[#A1A1AA]">
                {filteredTrail.map((rec) => {
                  const dec = String(rec.decision || rec.gate_decision || '').toUpperCase();
                  const badgeClass =
                    dec === 'APPROVED'
                      ? 'bg-[#059669] text-white font-bold border-transparent'
                      : dec === 'REJECTED'
                      ? 'bg-[#DC2626] text-white font-bold border-transparent'
                      : 'bg-[#D97706] text-white font-bold border-transparent';
                  const amt = Number(rec.financial_amount_inr ?? rec.amount_inr ?? 0);

                  return (
                    <tr key={rec.audit_id} className="hover:bg-[#1E1E1E] transition-colors">
                      <td className="py-2.5 text-[10px] text-[#71717A]">
                        {formatTimestamp(rec.timestamp)}
                      </td>
                      <td className="py-2.5 font-bold text-[#FAFAFA] truncate">
                        {rec.order_id}
                      </td>
                      <td className="py-2.5 text-[#A1A1AA] truncate" title={rec.claim_reason}>
                        {rec.claim_reason}
                      </td>
                      <td className="py-2.5">
                        <span className={`px-1.5 py-0.5 rounded text-[10px] font-bold ${badgeClass}`}>
                          {dec || 'RECORDED'}
                        </span>
                      </td>
                      <td className="py-2.5 text-[#0052FF] font-semibold truncate">
                        {rec.action_executed || rec.action}
                      </td>
                      <td className="py-2.5 font-bold text-right text-[#FAFAFA] whitespace-nowrap font-mono tabular-nums">
                        ₹{formatINR(amt)}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>

          {/* Mobile Cards View (< 768px) */}
          <div className="block md:hidden space-y-3 w-full">
            {filteredTrail.map((rec) => {
              const dec = String(rec.decision || rec.gate_decision || '').toUpperCase();
              const badgeClass =
                dec === 'APPROVED'
                  ? 'bg-[#059669] text-white font-bold border-transparent'
                  : dec === 'REJECTED'
                  ? 'bg-[#DC2626] text-white font-bold border-transparent'
                  : 'bg-[#D97706] text-white font-bold border-transparent';
              const amt = Number(rec.financial_amount_inr ?? rec.amount_inr ?? 0);

              return (
                <div
                  key={rec.audit_id}
                  className="p-3.5 rounded-[8px] border border-[#27272A] bg-[#1E1E1E] flex flex-col gap-2 w-full font-sans text-xs"
                >
                  <div className="flex items-start justify-between gap-2">
                    <div>
                      <span className="text-[10px] font-mono text-[#71717A] uppercase tracking-wider block">
                        Order Reference
                      </span>
                      <span className="font-mono font-bold text-xs text-[#0052FF]">
                        {rec.order_id}
                      </span>
                    </div>
                    <span className={`px-2 py-0.5 rounded text-[10px] font-mono font-bold ${badgeClass}`}>
                      {dec || 'RECORDED'}
                    </span>
                  </div>

                  <div className="border-t border-b border-[#27272A] py-2 space-y-1">
                    <div className="text-[#A1A1AA] font-medium">
                      <span className="text-[10px] text-[#71717A] font-mono uppercase block">Reason:</span>
                      {rec.claim_reason}
                    </div>
                    <div className="flex items-center justify-between text-[11px] font-mono text-[#71717A] pt-1">
                      <span>Action: <strong className="text-[#0052FF]">{rec.action_executed || rec.action}</strong></span>
                      <span>{formatTimestamp(rec.timestamp)}</span>
                    </div>
                  </div>

                  <div className="flex items-center justify-between pt-1 font-mono">
                    <span className="text-[#71717A] text-[11px]">Settled Amount:</span>
                    <span className="font-black text-sm text-[#FAFAFA] tabular-nums">
                      ₹{formatINR(amt)}
                    </span>
                  </div>
                </div>
              );
            })}
          </div>
        </div>
      )}
    </div>
  );
}
