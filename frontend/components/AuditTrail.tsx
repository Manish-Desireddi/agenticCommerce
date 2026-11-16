'use client';

import React, { useState } from 'react';
import Link from 'next/link';
import { ShieldCheck, ShieldAlert, Clock, Download, Filter, Check, Copy, ExternalLink, RotateCcw, Landmark, ReceiptText } from 'lucide-react';
import { LoadingState } from './states/LoadingState';
import { formatINR } from '@/utils/formatters';

export interface AuditEntry {
  audit_id: string;
  timestamp: string;
  action: string;
  status: string;
  user_intent: string;
  product_id?: string;
  amount_inr?: number;
  policy_checks?: Record<string, boolean>;
  gate_decision: string;
  reason?: string;
  execution_engine?: string;
  category?: 'gating' | 'saga' | 'resolutions' | string;
  order_id?: string;
  saga_id?: string;
}

interface AuditTrailProps {
  entries: AuditEntry[];
  isLoading?: boolean;
}

export const AuditTrail: React.FC<AuditTrailProps> = ({ entries = [], isLoading }) => {
  const [activeTab, setActiveTab] = useState<'ALL' | 'GATING' | 'SAGA' | 'RESOLUTIONS'>('ALL');
  const [decisionFilter, setDecisionFilter] = useState<'ALL' | 'APPROVED' | 'BLOCKED'>('ALL');
  const [copiedId, setCopiedId] = useState<string | null>(null);

  const tabFiltered = entries.filter((e) => {
    if (activeTab === 'ALL') return true;
    const cat = (e.category || '').toLowerCase();
    const act = (e.action || '').toLowerCase();
    if (activeTab === 'GATING') {
      return cat === 'gating' || (!cat && (act.includes('checkout') || act.includes('gate') || act.includes('intent')));
    }
    if (activeTab === 'SAGA') {
      return cat === 'saga' || act.includes('saga') || act.includes('rollback') || act.includes('compensat');
    }
    if (activeTab === 'RESOLUTIONS') {
      return cat === 'resolutions' || act.includes('credit') || act.includes('claim') || act.includes('refund') || act.includes('resolution');
    }
    return true;
  });

  const filteredEntries = tabFiltered.filter((e) => {
    if (decisionFilter === 'ALL') return true;
    if (decisionFilter === 'APPROVED') {
      return e.gate_decision === 'APPROVED' || e.status === 'completed' || e.status === 'settled' || e.status === 'SETTLED' || e.status === 'RESOLVED';
    }
    if (decisionFilter === 'BLOCKED') {
      const blockedDecisions = ['REJECTED', 'BLOCKED', 'GATED', 'GATED_MANUAL_STEP_UP', 'ESCALATE_TO_SUPERVISOR', 'CIRCUIT_BREAK', 'ROLLED_BACK'];
      return blockedDecisions.includes(e.gate_decision) || blockedDecisions.includes(e.status);
    }
    return true;
  });

  const handleCopy = (id: string) => {
    navigator.clipboard.writeText(id);
    setCopiedId(id);
    setTimeout(() => setCopiedId(null), 2000);
  };

  const handleExportJSON = () => {
    const dataStr = 'data:text/json;charset=utf-8,' + encodeURIComponent(JSON.stringify(entries, null, 2));
    const downloadAnchor = document.createElement('a');
    downloadAnchor.setAttribute('href', dataStr);
    downloadAnchor.setAttribute('download', `agentic_commerce_audit_trail_${Date.now()}.json`);
    document.body.appendChild(downloadAnchor);
    downloadAnchor.click();
    downloadAnchor.remove();
  };

  return (
    <div className="blade-card p-5 sm:p-6 flex flex-col gap-4">
      {/* Header */}
      <div className="flex items-center justify-between gap-2 pb-3 border-b border-blade-canvas-border">
        <div className="flex items-center gap-2.5">
          <div className="w-7 h-7 rounded-[5px] bg-[#1E1E1E] text-[#059669] border border-[#27272A] flex items-center justify-center">
            <ShieldCheck className="w-4 h-4" />
          </div>
          <div>
            <h3 className="text-xs font-bold text-blade-text-primary uppercase tracking-wider font-sans">
              Financial & Governance Audit Ledger
            </h3>
            <span className="text-[11px] text-blade-text-muted">
              PostgreSQL Immutable Trail • Saga Reversals • Statutory GST
            </span>
          </div>
        </div>

        <button
          onClick={handleExportJSON}
          className="p-1.5 rounded-[5px] bg-blade-canvas-elevated hover:bg-[#F1F5F9] text-blade-text-primary border border-blade-canvas-border-hover transition-colors cursor-pointer"
          title="Export Audit Trail JSON"
        >
          <Download className="w-3.5 h-3.5" />
        </button>
      </div>

      {/* 3 Unified Functional Tabs */}
      <div className="grid grid-cols-4 gap-1 p-1 rounded-[6px] bg-[#1E1E1E] border border-[#27272A] text-[11px] font-mono">
        <button
          onClick={() => setActiveTab('ALL')}
          className={`py-1.5 px-2 rounded-[4px] font-semibold transition-all truncate text-center cursor-pointer ${
            activeTab === 'ALL'
              ? 'bg-[#141414] text-blade-primary-accent  border border-[#27272A] font-bold'
              : 'text-blade-text-muted hover:text-blade-text-primary'
          }`}
        >
          All ({entries.length})
        </button>
        <button
          onClick={() => setActiveTab('GATING')}
          className={`py-1.5 px-2 rounded-[4px] font-semibold transition-all truncate text-center cursor-pointer flex items-center justify-center gap-1 ${
            activeTab === 'GATING'
              ? 'bg-[#141414] text-blade-primary-accent  border border-[#27272A] font-bold'
              : 'text-blade-text-muted hover:text-blade-text-primary'
          }`}
        >
          <ReceiptText className="w-3 h-3 hidden sm:inline" />
          <span>Gating</span>
        </button>
        <button
          onClick={() => setActiveTab('SAGA')}
          className={`py-1.5 px-2 rounded-[4px] font-semibold transition-all truncate text-center cursor-pointer flex items-center justify-center gap-1 ${
            activeTab === 'SAGA'
              ? 'bg-[#141414] text-blade-primary-accent  border border-[#27272A] font-bold'
              : 'text-blade-text-muted hover:text-blade-text-primary'
          }`}
        >
          <RotateCcw className="w-3 h-3 hidden sm:inline" />
          <span>Saga Receipts</span>
        </button>
        <button
          onClick={() => setActiveTab('RESOLUTIONS')}
          className={`py-1.5 px-2 rounded-[4px] font-semibold transition-all truncate text-center cursor-pointer flex items-center justify-center gap-1 ${
            activeTab === 'RESOLUTIONS'
              ? 'bg-[#141414] text-blade-primary-accent  border border-[#27272A] font-bold'
              : 'text-blade-text-muted hover:text-blade-text-primary'
          }`}
        >
          <Landmark className="w-3 h-3 hidden sm:inline" />
          <span>Resolutions</span>
        </button>
      </div>

      {/* Decision Sub-filter Tabs */}
      <div className="flex items-center gap-1.5 p-1 rounded-[5px] bg-[#0A0A0A] border border-[#27272A] text-[11px] font-mono">
        {(['ALL', 'APPROVED', 'BLOCKED'] as const).map((f) => (
          <button
            key={f}
            onClick={() => setDecisionFilter(f)}
            className={`flex-1 py-1 rounded-[4px] font-bold transition-all cursor-pointer ${
              decisionFilter === f
                ? 'bg-[#141414] text-blade-primary-accent  border border-[#27272A]'
                : 'text-blade-text-muted hover:text-blade-text-primary'
            }`}
          >
            {f}
          </button>
        ))}
      </div>

      {/* Audit Entries List */}
      <div className="space-y-2.5 max-h-[520px] overflow-y-auto pr-1">
        {isLoading ? (
          <LoadingState type="audit-shimmer" />
        ) : filteredEntries.length === 0 ? (
          <div className="p-6 rounded-[5px] bg-blade-canvas-elevated border border-blade-canvas-border text-center text-xs font-mono text-blade-text-muted">
            No audit records matching '{activeTab}' / '{decisionFilter}' filter.
          </div>
        ) : (
          filteredEntries.map((item, idx) => {
            const isApproved =
              item.gate_decision === 'APPROVED' ||
              item.status === 'completed' ||
              item.status === 'settled' ||
              item.status === 'SETTLED' ||
              item.status === 'RESOLVED';

            return (
              <div
                key={idx}
                className="p-3 rounded-[6px] bg-blade-canvas-elevated border border-blade-canvas-border hover:border-blade-canvas-border-hover transition-all text-xs font-mono flex flex-col gap-1.5"
              >
                <div className="flex items-center justify-between gap-2">
                  <div className="flex items-center gap-1.5">
                    <span
                      className={`text-[10px] font-bold px-2 py-0.5 rounded-[4px] border border-transparent font-mono ${
                        isApproved
                          ? 'bg-[#059669] text-white'
                          : 'bg-[#DC2626] text-white'
                      }`}
                    >
                      {item.gate_decision || item.status}
                    </span>

                    {item.category && (
                      <span className="text-[9px] uppercase px-1.5 py-0.5 rounded bg-[#1E1E1E] text-[#FAFAFA] border border-[#27272A] font-semibold">
                        {item.category}
                      </span>
                    )}
                  </div>

                  {item.amount_inr !== undefined && item.amount_inr > 0 && (
                    <span className="font-bold text-blade-text-primary font-mono tabular-nums">
                      ₹{formatINR(item.amount_inr)}
                    </span>
                  )}
                </div>

                <div className="text-[11px] text-[#A1A1AA] font-sans line-clamp-2">
                  {item.user_intent || item.reason}
                </div>

                {/* Clickable Order Deep-Link & Timestamp */}
                <div className="flex items-center justify-between text-[10px] text-blade-text-muted pt-1.5 border-t border-blade-canvas-border">
                  <div className="flex items-center gap-2">
                    <button
                      onClick={() => handleCopy(item.audit_id)}
                      className="flex items-center gap-1 hover:text-blade-primary-accent transition-colors cursor-pointer"
                      title="Copy Audit ID"
                    >
                      <span>{item.audit_id.substring(0, 16)}...</span>
                      {copiedId === item.audit_id ? (
                        <Check className="w-2.5 h-2.5 text-emerald-600" />
                      ) : (
                        <Copy className="w-2.5 h-2.5" />
                      )}
                    </button>

                    {item.order_id && (
                      <Link
                        href={`/orders?orderId=${encodeURIComponent(item.order_id)}&highlight_audit=${encodeURIComponent(item.audit_id)}`}
                        className="text-blade-primary-accent hover:underline flex items-center gap-0.5"
                        title="View linked Order"
                      >
                        <span>{item.order_id.substring(0, 12)}</span>
                        <ExternalLink className="w-2.5 h-2.5" />
                      </Link>
                    )}
                  </div>

                  <span className="flex items-center gap-1 text-[10px] text-blade-text-muted">
                    <Clock className="w-2.5 h-2.5" />
                    {(() => {
                      try {
                        const d =
                          typeof item.timestamp === 'number'
                            ? new Date(item.timestamp * 1000)
                            : new Date(item.timestamp);
                        return isNaN(d.getTime())
                          ? 'Just now'
                          : d.toLocaleTimeString([], {
                              hour: '2-digit',
                              minute: '2-digit',
                              second: '2-digit',
                            });
                      } catch {
                        return 'Just now';
                      }
                    })()}
                  </span>
                </div>
              </div>
            );
          })
        )}
      </div>
    </div>
  );
};
