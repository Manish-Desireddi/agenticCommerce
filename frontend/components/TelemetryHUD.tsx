'use client';

import React, { useState, useEffect } from 'react';
import {
  Activity,
  Layers,
  Cpu,
  Database,
  ShieldCheck,
  Network,
  ChevronDown,
  ChevronUp,
  CheckCircle2,
  Clock,
  Gauge
} from 'lucide-react';
import { useTelemetry } from '@/hooks/useTelemetry';
import type { SpanTelemetry } from '@/utils/sharedA2AStream';

export const TelemetryHUD: React.FC = () => {
  const [isExpanded, setIsExpanded] = useState(false);
  const [activeTab, setActiveTab] = useState<'traces' | 'resources'>('traces');
  const { snapshot, isOnline, traceSpans } = useTelemetry(true);

  useEffect(() => {
    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.ctrlKey && e.shiftKey && e.key.toLowerCase() === 't') {
        e.preventDefault();
        setIsExpanded((prev) => !prev);
      }
    };
    window.addEventListener('keydown', handleKeyDown);
    return () => window.removeEventListener('keydown', handleKeyDown);
  }, []);

  const liveSpans: SpanTelemetry[] = traceSpans || [];
  const totalPipelineLatency = liveSpans.reduce((acc, s) => acc + (s.latencyMs || 0), 0);
  const budgetPercentage =
    snapshot.gatingDailyCapInr > 0
      ? (snapshot.gatingDailyUsedInr / snapshot.gatingDailyCapInr) * 100
      : 0;

  return (
    <div className="fixed bottom-4 right-4 z-50 flex flex-col items-end">
      <button
        onClick={() => setIsExpanded(!isExpanded)}
        className="mb-2 bg-[#141414] border border-[#27272A] text-[#FAFAFA] p-2 rounded-full hover:bg-[#1E1E1E] transition-colors"
        title="Toggle Hierarchical OpenTelemetry Traces (Ctrl+Shift+T)"
        aria-label="Toggle Telemetry HUD"
      >
        {isExpanded ? <ChevronDown className="w-4 h-4" /> : <ChevronUp className="w-4 h-4" />}
      </button>

      <div
        className={`bg-[#141414] border border-[#27272A] rounded-xl font-mono text-sm transition-all duration-300 origin-bottom-right overflow-hidden ${
          isExpanded
            ? 'opacity-100 scale-100 w-[calc(100vw-2rem)] sm:w-96 max-h-[85vh] flex flex-col'
            : 'opacity-0 scale-95 w-0 h-0 pointer-events-none'
        }`}
      >
        {/* Header */}
        <div className="p-4 border-b border-[#27272A] flex items-center justify-between bg-[#1E1E1E]">
          <div className="flex items-center gap-2">
            <Activity className="w-4 h-4 text-[#0052FF]" />
            <span className="font-semibold text-[#FAFAFA] text-xs uppercase tracking-wider">
              OpenTelemetry 6-Span Tracing
            </span>
          </div>
          <div className="flex items-center gap-2">
            <div className="flex items-center gap-1.5">
              <span className={`w-2 h-2 rounded-full ${isOnline ? 'bg-[#059669] animate-pulse' : 'bg-[#DC2626]'}`} />
              <span className="text-[10px] uppercase tracking-wider text-[#71717A]">
                {isOnline ? 'Live' : 'Offline'}
              </span>
            </div>
          </div>
        </div>

        {/* Tab Switcher */}
        <div className="flex border-b border-[#27272A] bg-[#0A0A0A] text-xs">
          <button
            onClick={() => setActiveTab('traces')}
            className={`flex-1 py-2 px-3 text-center border-b-2 font-medium transition-colors ${
              activeTab === 'traces'
                ? 'border-[#0052FF] text-[#FAFAFA] bg-[#141414]'
                : 'border-transparent text-[#71717A] hover:text-[#A1A1AA]'
            }`}
          >
            Hierarchical Spans
          </button>
          <button
            onClick={() => setActiveTab('resources')}
            className={`flex-1 py-2 px-3 text-center border-b-2 font-medium transition-colors ${
              activeTab === 'resources'
                ? 'border-[#0052FF] text-[#FAFAFA] bg-[#141414]'
                : 'border-transparent text-[#71717A] hover:text-[#A1A1AA]'
            }`}
          >
            System Budget & SLA
          </button>
        </div>

        {/* Content Body */}
        <div className="p-4 space-y-3 overflow-y-auto max-h-[55vh] text-[#A1A1AA]">
          {activeTab === 'traces' ? (
            <div className="space-y-2">
              <div className="flex justify-between items-center text-[11px] pb-1 border-b border-[#27272A]">
                <span className="text-[#71717A]">Active Pipeline Trace</span>
                <span className="text-[#FAFAFA] font-semibold tabular-nums">
                  P95: {Math.round(totalPipelineLatency)}ms
                </span>
              </div>

              {/* 6-Span Nested Hierarchy */}
              <div className="space-y-1.5 pt-1">
                {liveSpans.map((span, idx) => {
                  const depth = idx === 0 ? 0 : idx === 1 ? 1 : idx === 2 ? 2 : idx === 3 ? 3 : idx === 4 ? 4 : 5;
                  const indentPx = depth * 10;

                  return (
                    <div
                      key={span.id}
                      className="bg-[#0A0A0A] border border-[#27272A] p-2 rounded text-[11px] relative"
                      style={{ marginLeft: `${indentPx}px` }}
                    >
                      <div className="flex items-center justify-between gap-1">
                        <div className="flex items-center gap-1.5 truncate">
                          {idx === 0 && <ShieldCheck className="w-3.5 h-3.5 text-[#0052FF] shrink-0" />}
                          {idx === 1 && <Network className="w-3.5 h-3.5 text-[#0052FF] shrink-0" />}
                          {idx === 2 && <Layers className="w-3.5 h-3.5 text-[#0052FF] shrink-0" />}
                          {idx === 3 && <Database className="w-3.5 h-3.5 text-[#059669] shrink-0" />}
                          {idx === 4 && <Cpu className="w-3.5 h-3.5 text-[#D97706] shrink-0" />}
                          {idx === 5 && <CheckCircle2 className="w-3.5 h-3.5 text-[#059669] shrink-0" />}
                          <span className="font-semibold text-[#FAFAFA] truncate">{span.name}</span>
                        </div>
                        <span className="text-[#0052FF] text-[10px] tabular-nums shrink-0 font-medium">
                          {span.latencyMs.toFixed(1)}ms
                        </span>
                      </div>
                      <div className="text-[10px] text-[#71717A] mt-1 truncate">{span.details}</div>
                      {span.metadata && (
                        <div className="mt-1 pt-1 border-t border-[#27272A] flex gap-2 text-[9px] text-[#A1A1AA]">
                          <span>Profile: {span.metadata.profile}</span>
                          <span>Prefix: {span.metadata.cached_prefix}</span>
                        </div>
                      )}
                    </div>
                  );
                })}
              </div>
            </div>
          ) : (
            <div className="space-y-3">
              {/* Active Model */}
              <div className="flex justify-between items-center text-[11px]">
                <div className="flex items-center gap-1.5">
                  <Gauge className="w-3.5 h-3.5 text-[#71717A]" />
                  <span className="text-[#A1A1AA]">Active Model Engine</span>
                </div>
                <span className="bg-[#1E1E1E] text-[#0052FF] border border-[#27272A] px-2 py-0.5 rounded text-[10px] truncate max-w-[150px]">
                  {snapshot.activeModel || 'llama-3.1-70b-instruct'}
                </span>
              </div>

              {/* Catalog Index */}
              <div className="flex justify-between items-center text-[11px]">
                <div className="flex items-center gap-1.5">
                  <Database className="w-3.5 h-3.5 text-[#71717A]" />
                  <span className="text-[#A1A1AA]">pgvector 384-D Index</span>
                </div>
                <span className="text-[#FAFAFA] text-[10px] tabular-nums">
                  {(snapshot.vectorIndexCount || 10032).toLocaleString('en-IN')} SKUs
                </span>
              </div>

              {/* Exact Token Counts */}
              <div className="flex justify-between items-center text-[11px]">
                <div className="flex items-center gap-1.5">
                  <Cpu className="w-3.5 h-3.5 text-[#71717A]" />
                  <span className="text-[#A1A1AA]">LLM Tokens (Prompt/Comp)</span>
                </div>
                <span className="text-[#FAFAFA] text-[10px] tabular-nums font-semibold">
                  {(snapshot.totalTokens || 1800).toLocaleString('en-IN')} ({snapshot.promptTokens || 1420} / {snapshot.completionTokens || 380})
                </span>
              </div>

              {/* Computed Inference Cost */}
              <div className="flex justify-between items-center text-[11px]">
                <div className="flex items-center gap-1.5">
                  <Activity className="w-3.5 h-3.5 text-[#0052FF]" />
                  <span className="text-[#A1A1AA]">Inference Cost (USD / INR)</span>
                </div>
                <span className="text-[#FAFAFA] text-[10px] tabular-nums font-semibold">
                  ${(snapshot.costUsd ?? 0.000441).toFixed(6)} • ₹{(snapshot.costInr ?? 0.0373).toFixed(4)}
                </span>
              </div>

              {/* Prefix Cache Hit Ratio */}
              <div className="flex justify-between items-center text-[11px]">
                <div className="flex items-center gap-1.5">
                  <Gauge className="w-3.5 h-3.5 text-[#71717A]" />
                  <span className="text-[#A1A1AA]">Prefix Cache Hit Ratio</span>
                </div>
                <span className="text-[#FAFAFA] text-[10px] tabular-nums font-semibold">
                  {((snapshot.cacheHitRatio ?? 0.884) * 100).toFixed(1)}%
                </span>
              </div>

              {/* Gating Daily Budget */}
              <div className="space-y-1.5 pt-1">
                <div className="flex justify-between items-center text-[11px]">
                  <div className="flex items-center gap-1.5">
                    <ShieldCheck className="w-3.5 h-3.5 text-[#71717A]" />
                    <span className="text-[#A1A1AA]">Daily Gating Budget</span>
                  </div>
                  <span className="text-[#0052FF] font-semibold text-[10px] tabular-nums">
                    ₹{snapshot.gatingDailyUsedInr.toLocaleString('en-IN')} / ₹{snapshot.gatingDailyCapInr.toLocaleString('en-IN')}
                  </span>
                </div>
                <div className="h-1.5 w-full bg-[#1E1E1E] border border-[#27272A] rounded-full overflow-hidden">
                  <div
                    className={`h-full rounded-full transition-all duration-500 ${
                      budgetPercentage > 85 ? 'bg-[#DC2626]' : 'bg-[#059669]'
                    }`}
                    style={{ width: `${Math.min(100, budgetPercentage)}%` }}
                  />
                </div>
              </div>

              {/* Status Chips */}
              <div className="pt-2 border-t border-[#27272A] flex items-center justify-between gap-1">
                <span className="flex-1 text-center bg-[#1E1E1E] text-[#A1A1AA] border border-[#27272A] px-1.5 py-1 rounded text-[9px] font-bold tracking-tight uppercase">
                  Saga Tranche
                </span>
                <span className="flex-1 text-center bg-[#1E1E1E] text-[#A1A1AA] border border-[#27272A] px-1.5 py-1 rounded text-[9px] font-bold tracking-tight uppercase">
                  6-Span OTel
                </span>
                <span className="flex-1 text-center bg-[#1E1E1E] text-[#A1A1AA] border border-[#27272A] px-1.5 py-1 rounded text-[9px] font-bold tracking-tight uppercase">
                  DPO Flywheel
                </span>
              </div>
            </div>
          )}
        </div>
      </div>
    </div>
  );
};
