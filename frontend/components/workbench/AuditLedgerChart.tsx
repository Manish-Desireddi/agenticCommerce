'use client';

import React, { useState } from 'react';
import {
  BarChart,
  Bar,
  AreaChart,
  Area,
  XAxis,
  YAxis,
  Tooltip,
  ResponsiveContainer,
  ReferenceLine,
} from 'recharts';
import { ShieldCheck, BarChart3, TrendingUp } from 'lucide-react';
import type { AuditEntry } from '@/components/AuditTrail';
import { formatINR } from '@/utils/formatters';

interface AuditLedgerChartProps {
  entries: AuditEntry[];
  dailyCap?: number;
}

export function AuditLedgerChart({
  entries = [],
  dailyCap = 500000,
}: AuditLedgerChartProps) {
  const [activeTab, setActiveTab] = useState<'volume' | 'spending'>('volume');

  // Sort chronological: oldest-to-newest left-to-right
  const chronologicalEntries = [...entries].sort((a, b) => {
    const tA = a.timestamp ? new Date(a.timestamp).getTime() : 0;
    const tB = b.timestamp ? new Date(b.timestamp).getTime() : 0;
    return tA - tB;
  });

  // Format real timestamps for X-axis
  const volumeData = chronologicalEntries.map((entry, idx) => {
    const timeLabel = entry.timestamp
      ? new Date(entry.timestamp).toLocaleTimeString('en-IN', { hour: '2-digit', minute: '2-digit' })
      : `Tx ${idx + 1}`;
    const decision = (entry.gate_decision || entry.status || 'APPROVED').toUpperCase();
    const isApproved = ['APPROVED', 'SETTLED', 'PAID', 'COMPLETED'].includes(decision);
    return {
      name: timeLabel,
      APPROVED: isApproved ? 1 : 0,
      BLOCKED: !isApproved ? 1 : 0,
    };
  });

  // Prepare data for spending chart (cumulative sum) with real time labels, excluding BLOCKED/REJECTED
  let cumulative = 0;
  const spendingData = chronologicalEntries.map((entry, idx) => {
    const decision = (entry.gate_decision || entry.status || 'APPROVED').toUpperCase();
    const isApproved = ['APPROVED', 'SETTLED', 'PAID', 'COMPLETED'].includes(decision);
    const entryAmount = Number(entry.amount_inr ?? (entry as any).financial_amount_inr ?? 0);
    if (isApproved) {
      cumulative += entryAmount;
    }
    const timeLabel = entry.timestamp
      ? new Date(entry.timestamp).toLocaleTimeString('en-IN', { hour: '2-digit', minute: '2-digit' })
      : `Tx ${idx + 1}`;
    return {
      name: timeLabel,
      cumulativeAmount: cumulative,
      txAmount: entryAmount,
      status: isApproved ? 'APPROVED' : 'BLOCKED',
    };
  });

  const CustomTooltip = ({ active, payload, label }: any) => {
    if (active && payload && payload.length) {
      return (
        <div className="bg-[#1E1E1E] border border-[#27272A] rounded-[6px] p-3 font-mono text-xs">
          <p className="font-bold text-[#FAFAFA] mb-2">{label}</p>
          {payload.map((entry: any, index: number) => {
            const valDisplay = typeof entry.value === 'number' && entry.dataKey === 'cumulativeAmount'
              ? `₹${formatINR(entry.value)}`
              : entry.value;
            return (
              <p
                key={`item-${index}`}
                style={{ color: entry.color }}
                className="flex justify-between gap-4"
              >
                <span>{entry.name}:</span>
                <span className="font-bold">{valDisplay}</span>
              </p>
            );
          })}
        </div>
      );
    }
    return null;
  };

  return (
    <div className="bg-[#141414] border border-[#27272A] rounded-xl flex flex-col overflow-hidden">
      <div className="px-5 py-3.5 border-b border-[#27272A] bg-[#1E1E1E] flex flex-row items-center justify-between">
        <div className="flex items-center space-x-2">
          <ShieldCheck className="w-4 h-4 text-[#0052FF]" />
          <h3 className="text-xs font-bold font-mono uppercase tracking-wider text-[#FAFAFA]">
            Financial Ledger Analytics
          </h3>
        </div>
        <div className="flex bg-[#0A0A0A] p-1 rounded-full border border-[#27272A] space-x-1">
          <button
            onClick={() => setActiveTab('volume')}
            className={`flex items-center space-x-1 px-3 py-1 rounded-full text-xs font-semibold font-mono transition-colors ${
              activeTab === 'volume'
                ? 'bg-[#0052FF] text-white '
                : 'text-[#71717A] hover:text-[#FAFAFA]'
            }`}
          >
            <BarChart3 className="w-3.5 h-3.5" />
            <span>Volume</span>
          </button>
          <button
            onClick={() => setActiveTab('spending')}
            className={`flex items-center space-x-1 px-3 py-1 rounded-full text-xs font-semibold font-mono transition-colors ${
              activeTab === 'spending'
                ? 'bg-[#0052FF] text-white '
                : 'text-[#71717A] hover:text-[#FAFAFA]'
            }`}
          >
            <TrendingUp className="w-3.5 h-3.5" />
            <span>Spending</span>
          </button>
        </div>
      </div>

      <div className="p-5 h-[280px]">
        {chronologicalEntries.length === 0 ? (
          <div className="flex flex-col items-center justify-center h-full text-[#71717A] font-mono text-xs space-y-2">
            <ShieldCheck className="w-8 h-8 text-[#27272A]" />
            <p className="text-blade-text-muted font-semibold">Zero Recorded Transactions</p>
            <span className="text-[10px] text-[#64748B]">Audit ledger stream awaiting incoming telemetry</span>
          </div>
        ) : activeTab === 'volume' ? (
          <ResponsiveContainer width="100%" height="100%">
            <BarChart data={volumeData} margin={{ top: 10, right: 10, left: 0, bottom: 0 }}>
              <XAxis dataKey="name" fontSize={11} tick={{ fill: '#71717A' }} tickLine={false} axisLine={{ stroke: '#27272A' }} />
              <YAxis fontSize={11} tick={{ fill: '#71717A' }} tickLine={false} axisLine={{ stroke: '#27272A' }} />
              <Tooltip content={<CustomTooltip />} cursor={{ fill: 'rgba(255,255,255,0.03)' }} />
              <Bar dataKey="APPROVED" stackId="a" fill="#10B981" radius={[4, 4, 0, 0]} />
              <Bar dataKey="BLOCKED" stackId="a" fill="#EF4444" radius={[4, 4, 0, 0]} />
            </BarChart>
          </ResponsiveContainer>
        ) : (
          <ResponsiveContainer width="100%" height="100%">
            <AreaChart data={spendingData} margin={{ top: 10, right: 10, left: 0, bottom: 0 }}>
              <XAxis dataKey="name" fontSize={11} tick={{ fill: '#71717A' }} tickLine={false} axisLine={{ stroke: '#27272A' }} />
              <YAxis fontSize={11} tick={{ fill: '#71717A' }} tickLine={false} axisLine={{ stroke: '#27272A' }} />
              <Tooltip content={<CustomTooltip />} />
              <ReferenceLine
                y={dailyCap}
                label={{
                  position: 'insideTopLeft',
                  value: `Daily Cap ₹${formatINR(dailyCap)}`,
                  fill: '#EF4444',
                  fontSize: 11,
                  fontFamily: 'monospace'
                }}
                stroke="#EF4444"
                strokeDasharray="4 4"
              />
              <Area
                type="monotone"
                dataKey="cumulativeAmount"
                name="Spent (₹)"
                stroke="#0052FF"
                fill="rgba(0, 82, 255, 0.15)"
                strokeWidth={2}
              />
            </AreaChart>
          </ResponsiveContainer>
        )}
      </div>
    </div>
  );
}
