'use client';

import React, { useState, useEffect } from 'react';
import { Activity, ChevronDown, ChevronUp, CheckCircle2, AlertCircle, Clock } from 'lucide-react';
import type { SubAgentRecord } from '@/types/workbench.types';
import { sharedA2AStream } from '@/utils/sharedA2AStream';

interface SubAgentSwarmViewProps {
  subagents?: SubAgentRecord[];
  totalLatencyMs?: number;
  strategy?: string;
}

const INITIAL_SEARCH_SWARM: SubAgentRecord[] = [
  {
    agent_id: 'sub_s1_triage',
    role: 'System-1 Triage Router',
    tool_invoked: 'system_one_router',
    action_taken: 'Sub-10ms Route Classification',
    status: 'ACTIVE',
    output_summary: 'Fast-path intent triage evaluating catalog queries and policy boundaries.',
    latency_ms: 6,
    confidence_score: 0.98,
  },
  {
    agent_id: 'sub_ret_hybrid',
    role: 'Hybrid Catalog Retrieval',
    tool_invoked: 'Semantic & Spec Search',
    action_taken: 'Verified Brand Catalog Discovery',
    status: 'ACTIVE',
    output_summary: 'Verified merchant catalog discovery and calibrated semantic ranking.',
    latency_ms: 12,
    confidence_score: 0.91,
  },
];

const STEP_NAMES: Record<string, string> = {
  rag_search: 'Searched the catalog',
  check_stock: 'Checked stock',
  policy_lookup: 'Looked up return rules',
  price_check: 'Checked the price',
};

const plainStepName = (tool: string): string =>
  STEP_NAMES[tool] ?? tool.replace(/_/g, ' ').replace(/^\w/, (c) => c.toUpperCase());

export const SubAgentSwarmView: React.FC<SubAgentSwarmViewProps> = ({
  subagents = [],
  totalLatencyMs = 0,
  strategy = 'Helper agents'
}) => {
  const [expandedAgent, setExpandedAgent] = useState<string | null>(null);
  const [telemetryAgents, setTelemetryAgents] = useState<SubAgentRecord[]>([]);
  const [telemetryLatency, setTelemetryLatency] = useState<number>(0);

  useEffect(() => {
    // 1. Subscribe to shared /stream/a2a SSE stream
    const unsubscribe = sharedA2AStream.subscribe((state) => {
      if (state.subagents && state.subagents.length > 0) {
        setTelemetryAgents(state.subagents);
      }
    });

    // 2. Listen to active query turn telemetry events
    const handleWorkbenchTelemetry = (e: any) => {
      const detail = e.detail;
      if (detail && Array.isArray(detail.subagents) && detail.subagents.length > 0) {
        setTelemetryAgents(detail.subagents);
      }
      if (detail && typeof detail.latency === 'number') {
        setTelemetryLatency(detail.latency);
      }
    };

    if (typeof window !== 'undefined') {
      window.addEventListener('agentic:workbench_telemetry', handleWorkbenchTelemetry);
    }

    return () => {
      unsubscribe();
      if (typeof window !== 'undefined') {
        window.removeEventListener('agentic:workbench_telemetry', handleWorkbenchTelemetry);
      }
    };
  }, []);

  const activeSubagents =
    subagents && subagents.length > 0
      ? subagents
      : telemetryAgents.length > 0
      ? telemetryAgents
      : INITIAL_SEARCH_SWARM;

  const activeLatency = totalLatencyMs > 0 ? totalLatencyMs : telemetryLatency;

  return (
    <div className="bg-[#141414] border border-[#27272A] rounded-xl p-5 sm:p-6 space-y-4">
      {/* Header */}
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2 pb-3 border-b border-[#27272A]">
        <div className="flex items-center gap-2.5">
          <div className="w-7 h-7 rounded-[5px] bg-[#1E1E1E] border border-[#0052FF] flex items-center justify-center text-[#0052FF]">
            <Activity className="w-4 h-4" />
          </div>
          <div>
            <div className="flex items-center gap-2">
              <h3 className="text-xs font-bold text-[#FAFAFA] uppercase tracking-wider font-mono">
                Helper Agents
              </h3>
              <span className="text-[10px] font-mono px-2 py-0.5 rounded-[4px] bg-[#1E1E1E] text-[#A1A1AA] border border-[#27272A] font-semibold">
                {activeSubagents.length} helpers
              </span>
            </div>
            <span className="text-[11px] text-[#71717A] font-mono">
              Short-lived agents, one task each
            </span>
          </div>
        </div>

        {activeLatency > 0 && (
          <div className="flex items-center gap-1.5 px-2.5 py-1 rounded-[5px] bg-[#1E1E1E] border border-[#27272A] text-[11px] font-mono text-[#FAFAFA]">
            <Clock className="w-3.5 h-3.5 text-[#0052FF]" />
            <span>Total time:</span>
            <span className="text-[#0052FF] font-bold">{Math.round(activeLatency)}ms</span>
          </div>
        )}
      </div>

      {/* Grid of Sub-Agents */}
      <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-4 gap-3">
        {activeSubagents.map((agent) => {
          const isExpanded = expandedAgent === agent.agent_id;
          const isError = agent.status === 'error';

          return (
            <div
              key={agent.agent_id}
              className={`p-3.5 rounded-[8px] border transition-all text-xs font-mono flex flex-col justify-between ${
                isExpanded
                  ? 'bg-[#1E1E1E] border-[#0052FF] '
                  : 'bg-[#1E1E1E] border-[#27272A] hover:border-[#3F3F46]'
              }`}
            >
              <div>
                <div className="flex items-center justify-between gap-1 mb-2">
                  <span className="text-[10px] font-bold px-1.5 py-0.5 rounded bg-[#141414] text-[#FAFAFA] border border-[#27272A] whitespace-normal">
                    {agent.role}
                  </span>
                  <div className="flex items-center gap-1">
                    {isError ? (
                      <AlertCircle className="w-3.5 h-3.5 text-rose-400" />
                    ) : (
                      <CheckCircle2 className="w-3.5 h-3.5 text-emerald-400" />
                    )}
                    <span className="text-[10px] text-[#0052FF] font-bold">{agent.latency_ms}ms</span>
                  </div>
                </div>

                <div className="text-[10px] text-[#71717A] mb-2 truncate">
                  <span className="text-[#FAFAFA] font-semibold">Step:</span> {plainStepName(agent.tool_invoked)}
                </div>

                <p className="text-[11px] text-[#A1A1AA] line-clamp-2 leading-tight font-sans mb-2">
                  {agent.output_summary}
                </p>
              </div>

              <button
                onClick={() => setExpandedAgent(isExpanded ? null : agent.agent_id)}
                className="pt-2 border-t border-[#27272A] flex items-center justify-between text-[10px] text-[#0052FF] hover:text-[#0043D1] transition-colors cursor-pointer"
              >
                <span>{isExpanded ? 'Hide details' : 'Show details'}</span>
                {isExpanded ? <ChevronUp className="w-3 h-3" /> : <ChevronDown className="w-3 h-3" />}
              </button>

              {isExpanded && (
                <div className="mt-2 pt-2 border-t border-[#27272A] space-y-1 text-[10px] text-[#71717A] animate-fade-in font-mono">
                  <div>Status: <span className="text-emerald-400 font-bold">{agent.status}</span></div>
                  <div>Confidence: <span className="text-[#0052FF] font-bold">{(((agent.confidence_score !== undefined && agent.confidence_score !== null) ? agent.confidence_score : 0.88) * 100).toFixed(0)}%</span></div>
                  <div>Action: <span className="text-[#FAFAFA]">{agent.action_taken || 'Tool Execution'}</span></div>
                </div>
              )}
            </div>
          );
        })}
      </div>
    </div>
  );
};
