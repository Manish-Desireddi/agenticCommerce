'use client';

import React, { useState, useEffect } from 'react';
import {
  Activity,
  X,
  Network,
  ShoppingBag,
  ShieldCheck,
  RotateCcw,
  CalendarClock,
  Scale,
  ShieldAlert,
  Database,
  Bot,
  Key,
  Radio,
  RefreshCw,
  Terminal,
  Cpu,
} from 'lucide-react';
import { motion, AnimatePresence } from 'framer-motion';
import { getApiEndpoint, authFetch } from '@/utils/apiConfig';
import { sharedA2AStream } from '@/utils/sharedA2AStream';
import { useVisibleInterval } from '@/hooks/useVisibleInterval';

interface LiveAgentTelemetryDrawerProps {
  isOpen: boolean;
  onClose: () => void;
}

const AGENT_SPEC = [
  { id: 'orchestrator', name: 'Master Orchestrator', role: 'Coordination & Synthesis', color: 'text-blade-primary-accent', border: 'border-[#0052FF]', icon: Network },
  { id: 'commerce', name: 'CommerceAgent', role: 'Item Discovery & Stock', color: 'text-amber-400', border: 'border-[#D97706]', icon: ShoppingBag },
  { id: 'retention', name: 'RetentionAgent', role: 'Policy & Claims', color: 'text-emerald-400', border: 'border-[#059669]', icon: ShieldCheck },
  { id: 'rollback', name: 'SagaRollback', role: 'Order Verification & Compensation', color: 'text-orange-400', border: 'border-[#D97706]', icon: RotateCcw },
  { id: 'mandate_executor', name: 'MandateExecutor', role: 'Recurring Delivery & Settlement', color: 'text-blue-400', border: 'border-[#0052FF]', icon: CalendarClock },
  { id: 'negotiator', name: 'NegotiatorAgent', role: 'Pricing & Margin Optimization', color: 'text-rose-400', border: 'border-[#DC2626]', icon: Scale },
];

export const LiveAgentTelemetryDrawer: React.FC<LiveAgentTelemetryDrawerProps> = ({
  isOpen,
  onClose,
}) => {
  const [messages, setMessages] = useState<any[]>([]);
  const [isConnected, setIsConnected] = useState(false);
  const [stats, setStats] = useState({
    active_negotiation_sessions: 0,
    pending_reversals: 0,
    recurring_mandates_count: 0,
  });

  const fetchStats = async () => {
    try {
      const res = await authFetch('/commerce/swarm-stats');
      if (res.ok) {
        const data = await res.json();
        setStats({
          active_negotiation_sessions: Number(data.active_negotiation_sessions) || 0,
          pending_reversals: Number(data.pending_reversals) || 0,
          recurring_mandates_count: Number(data.recurring_mandates_count) || 0,
        });
      }
    } catch (e) {
      // Background telemetry polling
    }
  };

  // Only poll while the drawer is actually open.
  useVisibleInterval(fetchStats, 6000, isOpen);

  useEffect(() => {
    const unsubscribe = sharedA2AStream.subscribe((streamState) => {
      setIsConnected(streamState.isOnline);
      setMessages(streamState.events);
    });

    return unsubscribe;
  }, []);

  return (
    <AnimatePresence>
      {isOpen && (
        <div className="fixed inset-0 z-50 flex justify-end bg-black font-sans animate-in fade-in duration-200">
          <motion.div
            initial={{ x: '100%' }}
            animate={{ x: 0 }}
            exit={{ x: '100%' }}
            transition={{ type: 'spring', damping: 25, stiffness: 200 }}
            className="w-full max-w-xl h-full bg-[#141414] text-white border-l border-[#27272A] flex flex-col"
          >
            {/* Header */}
            <div className="p-4 sm:p-5 border-b border-[#27272A] bg-[#0052FF] flex items-center justify-between">
              <div className="flex items-center gap-2.5">
                <div className="w-8 h-8 rounded-[5px] bg-[#1E1E1E] border border-[#0052FF] flex items-center justify-center text-[#0052FF]">
                  <Activity className="w-4 h-4 animate-pulse" />
                </div>
                <div>
                  <div className="flex items-center gap-2">
                    <h2 className="text-sm font-bold tracking-tight text-white uppercase">
                      Live Agent Telemetry
                    </h2>
                    <span
                      className={`inline-flex items-center gap-1 px-1.5 py-0.5 rounded text-[9px] font-mono uppercase ${
                        isConnected
                          ? 'bg-[#059669] text-emerald-400 border border-[#059669]'
                          : 'bg-[#D97706] text-amber-400 border border-[#D97706]'
                      }`}
                    >
                      <Radio className="w-2.5 h-2.5 animate-pulse" />
                      {isConnected ? 'LIVE FEED ACTIVE' : 'CONNECTING'}
                    </span>
                  </div>
                  <p className="text-[11px] text-slate-300 font-mono">
                    Live agent activity
                  </p>
                </div>
              </div>
              <button
                onClick={onClose}
                aria-label="Close telemetry drawer"
                className="text-slate-400 hover:text-white transition-colors p-1.5 rounded-[4px] hover:bg-[#1E1E1E] cursor-pointer"
              >
                <X className="w-5 h-5" />
              </button>
            </div>

            {/* Live Metrics Grid */}
            <div className="p-4 grid grid-cols-3 gap-2.5 border-b border-[#27272A] bg-[#1E1E1E]">
              <div className="p-2.5 rounded-[5px] bg-[#141414] border border-[#27272A]">
                <span className="text-[10px] font-mono text-slate-400 block uppercase">
                  Negotiation Sessions
                </span>
                <span className="text-sm font-black font-mono text-rose-400">
                  {stats.active_negotiation_sessions}
                </span>
              </div>
              <div className="p-2.5 rounded-[5px] bg-[#141414] border border-[#27272A]">
                <span className="text-[10px] font-mono text-slate-400 block uppercase">
                  Pending Reversals
                </span>
                <span className="text-sm font-black font-mono text-orange-400">
                  {stats.pending_reversals}
                </span>
              </div>
              <div className="p-2.5 rounded-[5px] bg-[#141414] border border-[#27272A]">
                <span className="text-[10px] font-mono text-slate-400 block uppercase">
                  Active Mandates
                </span>
                <span className="text-sm font-black font-mono text-blue-400">
                  {stats.recurring_mandates_count}
                </span>
              </div>
            </div>

            {/* Active Subagents Spec */}
            <div className="p-4 border-b border-[#27272A] space-y-2">
              <span className="text-[10px] font-mono text-slate-400 uppercase tracking-wider block">
                Agents
              </span>
              <div className="grid grid-cols-2 gap-2">
                {AGENT_SPEC.map((ag) => {
                  const Icon = ag.icon;
                  return (
                    <div
                      key={ag.id}
                      className={`p-2 rounded-[4px] bg-[#1E1E1E] border ${ag.border} flex items-center gap-2`}
                    >
                      <Icon className={`w-3.5 h-3.5 shrink-0 ${ag.color}`} />
                      <div className="min-w-0">
                        <span className="text-[11px] font-bold text-slate-200 block truncate">
                          {ag.name}
                        </span>
                        <span className="text-[9px] font-mono text-slate-400 block truncate">
                          {ag.role}
                        </span>
                      </div>
                    </div>
                  );
                })}
              </div>
            </div>

            {/* Terminal Feed */}
            <div className="flex-1 p-4 overflow-y-auto space-y-2 font-mono text-xs">
              <div className="flex items-center justify-between pb-1 text-[11px] text-slate-400">
                <span className="flex items-center gap-1.5">
                  <Terminal className="w-3.5 h-3.5 text-blade-primary-accent" />
                  Agent Execution & Collaboration Feed
                </span>
                <span className="text-[10px] text-slate-400">{messages.length} events</span>
              </div>

              {messages.length === 0 ? (
                <div className="h-48 rounded-[6px] border border-dashed border-[#27272A] flex flex-col items-center justify-center text-center p-4">
                  <Cpu className="w-6 h-6 text-slate-400 mb-2 animate-pulse" />
                  <span className="text-xs text-slate-400">Listening to real-time agent updates...</span>
                  <span className="text-[10px] text-slate-400 mt-1">
                    Traces appear here during search, negotiation, checkout and resolution.
                  </span>
                </div>
              ) : (
                messages.map((m, idx) => (
                  <div
                    key={idx}
                    className="p-2.5 rounded-[4px] bg-[#1E1E1E] border border-[#27272A] space-y-1 text-slate-300"
                  >
                    <div className="flex items-center justify-between text-[10px] text-slate-400">
                      <span className="font-bold text-[#0052FF]">{m.agent || m.source || 'Agent Swarm'}</span>
                      <span>{m.timestamp ? new Date(m.timestamp).toLocaleTimeString() : 'now'}</span>
                    </div>
                    <p className="text-xs text-slate-200 leading-relaxed break-words">
                      {m.message || m.thought || m.action || JSON.stringify(m)}
                    </p>
                  </div>
                ))
              )}
            </div>

            {/* Footer */}
            <div className="p-3 bg-[#0052FF] border-t border-[#27272A] flex items-center justify-between text-[11px] font-mono text-slate-400">
              <span>Protocol: ReAct A2A Mesh</span>
              <span className="text-emerald-400">Zero Synthetic Mocks</span>
            </div>
          </motion.div>
        </div>
      )}
    </AnimatePresence>
  );
};

export const LiveAgentTelemetryPanel: React.FC = () => {
  const [messages, setMessages] = useState<any[]>([]);
  const [isConnected, setIsConnected] = useState(false);

  useEffect(() => {
    const unsubscribe = sharedA2AStream.subscribe((streamState) => {
      setIsConnected(streamState.isOnline);
      setMessages(streamState.events);
    });
    return unsubscribe;
  }, []);

  return (
    <div className="rounded-[8px] bg-[#141414] border border-[#27272A] text-white p-4 space-y-3 font-sans">
      <div className="flex items-center justify-between border-b border-[#27272A] pb-2.5">
        <div className="flex items-center gap-2">
          <Activity className="w-4 h-4 text-[#0052FF] animate-pulse" />
          <h3 className="text-xs font-bold font-mono uppercase tracking-wide">
            Live ReAct Agent Execution Graph
          </h3>
        </div>
        <span
          className={`inline-flex items-center gap-1 px-2 py-0.5 rounded text-[9px] font-mono uppercase ${
            isConnected
              ? 'bg-[#059669] text-emerald-400 border border-[#059669]'
              : 'bg-[#D97706] text-amber-400 border border-[#D97706]'
          }`}
        >
          <Radio className="w-2.5 h-2.5 animate-pulse" />
          {isConnected ? 'STREAM ACTIVE' : 'CONNECTING'}
        </span>
      </div>

      <div className="grid grid-cols-2 sm:grid-cols-3 gap-2">
        {AGENT_SPEC.slice(0, 4).map((ag) => {
          const Icon = ag.icon;
          return (
            <div
              key={ag.id}
              className={`p-2 rounded-[4px] bg-[#1E1E1E] border ${ag.border} flex items-center gap-2`}
            >
              <Icon className={`w-3.5 h-3.5 shrink-0 ${ag.color}`} />
              <div className="min-w-0">
                <span className="text-[10px] font-bold text-slate-200 block truncate">
                  {ag.name}
                </span>
                <span className="text-[8px] font-mono text-slate-400 block truncate">
                  {ag.role}
                </span>
              </div>
            </div>
          );
        })}
      </div>

      <div className="max-h-36 overflow-y-auto space-y-1.5 font-mono text-xs pt-1">
        {messages.length === 0 ? (
          <div className="p-3 text-center text-[11px] text-slate-400 bg-[#1E1E1E] rounded border border-dashed border-[#27272A]">
            Awaiting active multi-agent reasoning traces...
          </div>
        ) : (
          messages.slice(-4).map((m, idx) => (
            <div
              key={idx}
              className="p-2 rounded bg-[#1E1E1E] border border-[#27272A] text-[11px] text-slate-300"
            >
              <div className="flex items-center justify-between text-[9px] text-slate-400">
                <span className="font-bold text-[#0052FF]">{m.agent || m.source || 'Agent Swarm'}</span>
                <span>{m.timestamp ? new Date(m.timestamp).toLocaleTimeString() : 'now'}</span>
              </div>
              <p className="text-[11px] text-slate-200 truncate mt-0.5">
                {m.message || m.thought || m.action || JSON.stringify(m)}
              </p>
            </div>
          ))
        )}
      </div>
    </div>
  );
};
