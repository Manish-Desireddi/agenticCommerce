'use client';

import React from 'react';
import { Cpu, ShieldCheck } from 'lucide-react';
import { useTelemetry } from '@/hooks/useTelemetry';

export interface AgentConfidenceData {
  semantic_similarity_score?: number;
  vector_index_count?: number;
  vector_similarity_score?: number;
  faiss_similarity_score?: number;
  dense_vector_distance?: number;
  knowledge_graph_hops?: number;
  policy_gating_status?: string;
  recommended_subagents?: string[];
}

export interface ProductTelemetryHUDProps {
  productId: string;
  initialConfidence?: AgentConfidenceData;
}

export function ProductTelemetryHUD({ productId, initialConfidence }: ProductTelemetryHUDProps) {
  const { events, isOnline } = useTelemetry(true);

  // Find latest confidence event for this product
  const productEvents = events.filter((e: any) => e.product_id === productId || e.data?.product_id === productId);
  const latestEvent = productEvents[productEvents.length - 1] || {};
  const data = latestEvent.data || latestEvent.params || {};

  const scoreVal =
    data.semantic_similarity_score ??
    data.vector_similarity_score ??
    data.faiss_similarity_score ??
    initialConfidence?.semantic_similarity_score ??
    initialConfidence?.vector_similarity_score ??
    initialConfidence?.faiss_similarity_score ??
    null;
  const hasScore = scoreVal !== undefined && scoreVal !== null;
  const semantic_similarity_score: number | null = scoreVal;
  const dense_vector_distance: number | null = data.dense_vector_distance ?? initialConfidence?.dense_vector_distance ?? null;
  const knowledge_graph_hops: number | null = data.knowledge_graph_hops ?? initialConfidence?.knowledge_graph_hops ?? null;
  const policy_gating_status = data.policy_gating_status ?? initialConfidence?.policy_gating_status ?? (isOnline ? 'VERIFIED' : 'OFFLINE');
  const recommended_subagents = data.recommended_subagents ?? initialConfidence?.recommended_subagents ?? [];

  return (
    <div className="bg-blade-canvas-surface rounded-[8px] border border-blade-canvas-border overflow-hidden">
      <div className="p-4 bg-blade-canvas-elevated border-b border-blade-canvas-border flex items-center justify-between">
        <div className="flex items-center gap-2">
          <Cpu className="w-5 h-5 text-blade-primary-accent" />
          <div>
            <h3 className="text-sm font-bold text-blade-text-primary tracking-tight">
              Agent Confidence Telemetry HUD
            </h3>
            <p className="text-[10px] text-blade-text-muted font-mono">Search match metrics</p>
          </div>
        </div>
        <span className={`text-[10px] font-mono font-bold px-2 py-0.5 rounded border ${isOnline ? 'bg-[#059669] text-white font-bold border-transparent' : 'bg-[#DC2626] text-white font-bold border-transparent'}`}>
          {isOnline ? 'ONLINE' : 'OFFLINE'}
        </span>
      </div>

      <div className="p-4 space-y-4">
        <div className="p-4 rounded-[6px] bg-blade-canvas-elevated border border-blade-canvas-border space-y-2">
          <div className="flex justify-between items-center text-xs font-mono">
            <span className="text-blade-text-muted">Dense Semantic Similarity Score</span>
            <span className="font-bold text-blade-primary-accent">
              {hasScore && semantic_similarity_score !== null
                ? `${(semantic_similarity_score * 100).toFixed(1)}% Confidence`
                : 'Awaiting query telemetry'}
            </span>
          </div>
          <div className="w-full bg-blade-base border border-blade-border h-2 rounded-full overflow-hidden">
            <div 
              className="bg-blade-primary-accent h-full rounded-full transition-all duration-500" 
              style={{ width: `${semantic_similarity_score !== null ? (semantic_similarity_score * 100) : 0}%` }}
            />
          </div>
        </div>

        <div className="grid grid-cols-2 gap-3 text-xs font-mono">
          <div className="p-3 rounded-[5px] bg-blade-canvas-elevated border border-blade-canvas-border space-y-1">
            <span className="text-[10px] text-blade-text-muted block">Dense Vector Distance</span>
            <span className="text-sm font-bold text-blade-text-primary">
              {dense_vector_distance !== null ? dense_vector_distance.toFixed(3) : '—'}
            </span>
          </div>
          <div className="p-3 rounded-[5px] bg-blade-canvas-elevated border border-blade-canvas-border space-y-1">
            <span className="text-[10px] text-blade-text-muted block">Knowledge Graph Hops</span>
            <span className="text-sm font-bold text-blade-text-primary">
              {knowledge_graph_hops !== null ? `${knowledge_graph_hops} Hops` : '—'}
            </span>
          </div>
        </div>

        <div className="p-3.5 rounded-[5px] bg-blade-canvas-elevated border border-blade-canvas-border flex items-center justify-between text-xs font-mono">
          <div className="flex items-center gap-2">
            <ShieldCheck className="w-4 h-4 text-emerald-400" />
            <span className="text-blade-text-primary font-semibold">Policy Gating Status</span>
          </div>
          <span className="font-bold px-2 py-0.5 rounded bg-[#059669] text-white font-bold border-transparent text-[11px]">
            {policy_gating_status}
          </span>
        </div>

        {recommended_subagents.length > 0 && (
          <div className="space-y-2 pt-2 border-t border-blade-canvas-border">
            <span className="text-[11px] font-bold text-blade-text-primary uppercase font-mono tracking-wider block">
              Active Swarm Subagents
            </span>
            <div className="flex flex-wrap gap-1.5">
              {recommended_subagents.map((agent: string, idx: number) => (
                <span 
                  key={idx} 
                  className="text-[10px] font-mono px-2 py-1 rounded-[4px] bg-blade-primary-subtle text-blade-primary-accent border border-[#0052FF] font-semibold"
                >
                  @{agent}
                </span>
              ))}
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
