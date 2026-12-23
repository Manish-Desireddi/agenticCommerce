'use client';
import { PageBanner } from '@/components/PageBanner';


import React, { useState, useEffect } from 'react';
import { Network, ShoppingBag, ShieldCheck, RotateCcw, CalendarClock, Scale, Activity, ArrowRightLeft, Database, Key, Loader2 } from 'lucide-react';
import { motion, AnimatePresence } from 'framer-motion';
import { useAuth } from '@/context/AuthContext';
import { useConfig } from '@/context/ConfigContext';
import { toast } from 'sonner';
import { getApiEndpoint, authFetch } from '@/utils/apiConfig';
import { useVisibleInterval } from '@/hooks/useVisibleInterval';
import { sharedA2AStream } from '@/utils/sharedA2AStream';
import { BreadcrumbNav } from '@/components/BreadcrumbNav';

// Backend method names look like "tools/call" or "rag_search"; show them as short sentences.
const friendlyLabel = (raw: unknown): string => {
  const text = String(raw ?? '').replace(/[._/]+/g, ' ').replace(/\s+/g, ' ').trim();
  return text ? text.charAt(0).toUpperCase() + text.slice(1) : 'Update';
};

const AGENTS = [
  { id: 'assistant', name: 'Shopping Agent', role: 'Works out what you need and decides which tools to use', color: 'text-amber-400', bg: 'bg-[#1E1E1E]', border: 'border-[#27272A]', icon: ShoppingBag },
  { id: 'negotiate_price', name: 'Price Negotiator', role: 'Decides whether to accept, hold or counter your offer', color: 'text-rose-400', bg: 'bg-[#1E1E1E]', border: 'border-[#27272A]', icon: Scale },
  { id: 'check_return', name: 'Returns Agent', role: 'Weighs a return and proposes a fair outcome', color: 'text-emerald-400', bg: 'bg-[#1E1E1E]', border: 'border-[#27272A]', icon: ShieldCheck },
  { id: 'bundle_planner', name: 'Set Planner', role: 'Finds every part of a setup within the budget', color: 'text-blue-400', bg: 'bg-[#1E1E1E]', border: 'border-[#27272A]', icon: Network },
];

export default function AgentTracePage() {
  const { triggerSuccessModal, triggerSecurityModal } = useConfig();
  const { user } = useAuth();
  const isMerchantAdmin = user?.role === 'merchant_admin';
  const [messages, setMessages] = useState<any[]>([]);
  const [isPlaying, setIsPlaying] = useState(true);
  const [isSyncing, setIsSyncing] = useState(false);
  const [isBatching, setIsBatching] = useState(false);
  const [isFlushing, setIsFlushing] = useState(false);
  const [isRunning, setIsRunning] = useState(false);
  const [task, setTask] = useState('A gift under ₹2,000 for someone who runs every morning');
  const [answer, setAnswer] = useState<string | null>(null);
  const [swarmStats, setSwarmStats] = useState({
    active_negotiation_sessions: 0,
    pending_reversals: 0,
    recurring_mandates_count: 0,
  });

  const fetchMessageBus = async () => {
    try {
      const res = await authFetch('/architecture/message-bus?limit=15');
      if (res.ok) {
        const data = await res.json();
        if (Array.isArray(data) && data.length > 0) {
          setMessages(prev => {
            const seen = new Set(prev.map(m => m.id));
            const fresh = data.filter((m: any) => (seen.has(m.id) ? false : (seen.add(m.id), true)));
            return [...prev, ...fresh].slice(-20);
          });
        }
      }
    } catch (e) {
      console.debug('Failed to fetch message bus:', e);
    }
  };

  useEffect(() => {
    fetchMessageBus();
  }, []);

  const handleRunTask = async (event: React.FormEvent) => {
    event.preventDefault();
    if (isRunning || !task.trim()) return;
    setIsRunning(true);
    setAnswer(null);
    try {
      const res = await authFetch('/commerce/chat', { method: 'POST', timeoutMs: 105_000, body: JSON.stringify({ query: task.trim() }) });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data.detail || 'The assistant could not answer.');
      setAnswer(data.output?.agent_explanation || null);
      await fetchMessageBus();
    } catch (err: any) {
      toast.error(err.message || 'The assistant could not answer.');
    } finally {
      setIsRunning(false);
    }
  };

  const fetchSwarmStats = async () => {
    try {
      const res = await authFetch('/commerce/swarm-stats');
      if (res.ok) {
        const data = await res.json();
        setSwarmStats({
          active_negotiation_sessions: Number(data.active_negotiation_sessions) || 0,
          pending_reversals: Number(data.pending_reversals) || 0,
          recurring_mandates_count: Number(data.recurring_mandates_count) || 0,
        });
      }
    } catch (e) {
      console.debug('Failed to fetch swarm stats:', e);
    }
  };

  useVisibleInterval(fetchSwarmStats, 10_000);

  const handleFlushNegotiator = async () => {
    if (isFlushing) return;
    setIsFlushing(true);
    try {
      const res = await authFetch('/commerce/flush-negotiator', { method: 'POST' });
      if (res.ok) {
        const data = await res.json();
        toast.success(data.message || 'Negotiator pricing sessions flushed.');
        fetchSwarmStats();
      } else {
        toast.error('Failed to flush pricing sessions.');
      }
    } catch (e: any) {
      toast.error(e.message || 'Error flushing sessions.');
    } finally {
      setIsFlushing(false);
    }
  };

  useEffect(() => {
    if (!isPlaying) return;

    let eventSource: EventSource | null = null;
    let isDisposed = false;
    let retryTimer: ReturnType<typeof setTimeout> | null = null;

    // The bearer token never goes in the URL (the server rejects it, and URLs end up in logs and history).
    // A short-lived single-use ticket is issued over an authenticated POST instead, then spent on connect.
    const connect = async () => {
      if (isDisposed) return;
      try {
        const res = await authFetch('/stream/ticket', { method: 'POST', timeoutMs: 10_000 });
        if (!res.ok) throw new Error(`ticket request failed (HTTP ${res.status})`);
        const { ticket } = await res.json();
        if (!ticket || isDisposed) return;

        eventSource = new EventSource(`${getApiEndpoint('/stream/a2a')}?ticket=${encodeURIComponent(ticket)}`);

        eventSource.onmessage = (event) => {
          if (isDisposed) return;
          try {
            const msg = JSON.parse(event.data);
            if (
              msg.type === 'ping' ||
              msg.type === 'heartbeat' ||
              msg.type === 'warning' ||
              msg.event === 'swarm.handshake' ||
              msg.event === 'telemetry.heartbeat' ||
              msg.event === 'telemetry.status' ||
              !msg.method ||
              (!msg.from && !msg.to)
            ) {
              return;
            }
            // The same frame can arrive from both the history fetch and the live stream; keep one per id.
            setMessages(prev => (prev.some(m => m.id && m.id === msg.id) ? prev : [...prev, msg]).slice(-10));
          } catch (err) {
            console.debug('[A2A Telemetry] Unparsed stream frame:', err);
          }
        };

        // A spent ticket cannot be reused by EventSource's own reconnect, so drop it and fetch a fresh one.
        eventSource.onerror = () => {
          eventSource?.close();
          eventSource = null;
          if (!isDisposed) retryTimer = setTimeout(connect, 5000);
        };
      } catch (err) {
        console.debug('[A2A Telemetry] Stream connect failed, retrying:', err);
        if (!isDisposed) retryTimer = setTimeout(connect, 8000);
      }
    };

    connect();

    return () => {
      isDisposed = true;
      if (retryTimer) clearTimeout(retryTimer);
      eventSource?.close();
    };
  }, [isPlaying]);

  const handleForceSync = async () => {
    if (isSyncing) return;
    setIsSyncing(true);
    try {
      const res = await authFetch('/commerce/saga-rollback', {
        method: 'POST',
        body: JSON.stringify({
          workflow_name: 'saga_rollback',
          instruction: 'Trigger SagaRollback for pending reversals'
        })
      });

      if (!res.ok) {
        throw new Error(`Saga rollback returned status ${res.status}`);
      }

      const data = await res.json();
      toast.success(data.message || 'Reversal check started');
      triggerSuccessModal({ message: 'Reversal check started' });
    } catch (err: any) {
      console.error('[Agents/Page] Failed to trigger Saga Rollback:', err);
      toast.error(`Reversal check failed: ${err.message || 'Unknown network disruption'}`);
    } finally {
      setIsSyncing(false);
    }
  };

  const handleExecuteBatch = async () => {
    if (isBatching) return;
    setIsBatching(true);
    try {
      const res = await authFetch('/commerce/batch-mandates', {
        method: 'POST',
        body: JSON.stringify({
          workflow_name: 'mandate_executor',
          instruction: 'Execute pending batch mandates'
        })
      });

      if (!res.ok) {
        throw new Error(`Batch mandates returned status ${res.status}`);
      }

      const data = await res.json();
      toast.success(data.message || 'Scheduled payments started');
      triggerSuccessModal({ message: 'Scheduled payments started' });
    } catch (err: any) {
      console.error('[Agents/Page] Failed to execute batch mandates:', err);
      toast.error(`Scheduled payments failed: ${err.message || 'Unknown network disruption'}`);
    } finally {
      setIsBatching(false);
    }
  };

  return (
    <div className="min-h-screen bg-blade-canvas-bg text-blade-text-primary flex flex-col font-sans selection:bg-[#0052FF] selection:text-white">
      <div className="flex-1 w-full max-w-[94vw] 2xl:max-w-[1680px] mx-auto px-4 sm:px-8 lg:px-12 py-6 space-y-6">
        <main className="flex-1 flex flex-col gap-6 w-full max-w-full overflow-hidden transition-all duration-300">
          <BreadcrumbNav items={[{ label: 'Agent Activity' }]} />
          <PageBanner
            title="Agent Activity"
            description="Give the agent a task and see every tool it chooses, why it chose it, and what came back."
            badgeText="Live Activity"
            BadgeIcon={Activity}
          >
            <div className="flex items-center gap-3">
              <button 
                onClick={() => { setMessages([]); setIsPlaying(!isPlaying); }}
                className="h-9 flex items-center gap-2 px-3.5 blade-btn-primary text-xs font-mono rounded-md transition-all cursor-pointer"
              >
                {isPlaying ? 'Pause' : 'Restart'}
              </button>
            </div>
          </PageBanner>

          <form onSubmit={handleRunTask} className="flex flex-col sm:flex-row gap-3 p-5 rounded-xl bg-[#141414] border border-[#27272A]">
            <label htmlFor="agent-task" className="sr-only">Task for the agent</label>
            <input
              id="agent-task"
              value={task}
              onChange={(e) => setTask(e.target.value)}
              maxLength={500}
              className="blade-input flex-1 min-w-0 px-3.5 h-11 text-sm"
            />
            <button type="submit" disabled={isRunning || !task.trim()} className="h-11 px-4 inline-flex items-center justify-center gap-2 blade-btn-primary text-xs font-bold rounded-md disabled:opacity-50 cursor-pointer">
              {isRunning ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Network className="w-3.5 h-3.5" />}
              {isRunning ? 'Working…' : 'Run this task'}
            </button>
          </form>
          {answer && <p role="status" className="p-5 rounded-xl bg-[#141414] border border-[#27272A] text-sm text-[#FAFAFA] leading-relaxed whitespace-pre-line">{answer}</p>}

          <div className="grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-4 gap-4">
          {AGENTS.map(agent => (
            <div key={agent.id} className="p-5 sm:p-6 rounded-xl bg-[#141414] border border-[#27272A] relative overflow-hidden">
              <agent.icon className={`w-6 h-6 ${agent.color} mb-4 relative z-10`} />
              <h3 className="text-blade-text-primary font-bold tracking-tight relative z-10">{agent.name}</h3>
              <p className="text-xs text-blade-text-muted font-mono mt-1 relative z-10">{agent.role}</p>
            </div>
          ))}
        </div>

        <div className="bg-[#141414] border border-[#27272A] rounded-xl p-5 sm:p-6 min-h-[400px]">
          <h3 className="text-sm font-mono text-blade-text-muted uppercase tracking-wider mb-6 flex items-center gap-2">
            <ArrowRightLeft className="w-4 h-4" /> What the agent did
          </h3>
          
          <div className="space-y-4">
            <AnimatePresence>
              {messages.filter(msg => msg && msg.method && (msg.from !== 'Unknown' || msg.to !== 'Unknown')).map((msg) => {
                const defaultAgent = { name: 'Unknown', color: 'text-slate-400', bg: 'bg-[#1E1E1E]', border: 'border-[#27272A]' };
                const source = AGENTS.find(a => a.id === msg.from) || { ...defaultAgent, name: msg.from || 'Unknown' };
                const dest = AGENTS.find(a => a.id === msg.to) || { ...defaultAgent, name: msg.to || 'Unknown' };
                
                return (
                  <motion.div
                    key={msg.id}
                    initial={{ opacity: 0, y: 10, scale: 0.98 }}
                    animate={{ opacity: 1, y: 0, scale: 1 }}
                    exit={{ opacity: 0, scale: 0.95 }}
                    className="flex flex-col md:flex-row items-start md:items-center gap-4 p-4 rounded-lg bg-[#1E1E1E] border border-[#27272A]"
                  >
                    <div className="flex items-center gap-3 w-full md:w-1/3">
                      <span className={`text-xs font-mono px-2 py-1 rounded ${source.bg} ${source.color}`}>{source.name}</span>
                      <ArrowRightLeft className="w-4 h-4 text-blade-text-muted" />
                      <span className={`text-xs font-mono px-2 py-1 rounded ${dest.bg} ${dest.color}`}>{dest.name}</span>
                    </div>
                    
                    <div className="flex-1 w-full bg-[#0A0A0A] rounded p-2.5 font-mono text-xs overflow-x-auto border border-[#27272A] text-blade-text-primary min-w-0 max-w-full flex flex-wrap items-center gap-1.5">
                      <span className="text-[#0052FF] font-semibold">{friendlyLabel(msg.method)}</span>
                      {msg.params && typeof msg.params === 'object' && !Array.isArray(msg.params) ? (
                        Object.entries(msg.params).map(([k, v]) => (
                          <span
                            key={k}
                            className="bg-[#141414] border border-[#27272A] px-2 py-0.5 rounded font-mono text-2xs text-[#A1A1AA]"
                          >
                            <span className="text-[#71717A]">{friendlyLabel(k)}:</span>{' '}
                            <span className="text-[#FAFAFA] font-medium">
                              {typeof v === 'object' ? JSON.stringify(v) : String(v)}
                            </span>
                          </span>
                        ))
                      ) : (
                        <span className="text-[#A1A1AA] text-2xs break-all">
                          {JSON.stringify(msg.params)}
                        </span>
                      )}
                    </div>
                    
                    <div className="w-24 text-right shrink-0">
                      <span className={`text-[10px] font-mono uppercase tracking-wider px-2 py-1 rounded-[4px] border ${
                        msg.status === 'success' ? 'bg-[#059669] text-white border-transparent font-bold' : 'bg-[#D97706] text-white border-transparent font-bold'
                      }`}>
                        {msg.status}
                      </span>
                    </div>
                  </motion.div>
                );
              })}
            </AnimatePresence>
            {messages.length === 0 && (
              <div className="flex items-center justify-center min-h-[160px] text-blade-text-muted font-mono text-xs">
                Nothing yet. Run a task above or chat with the assistant.
              </div>
            )}
          </div>
        </div>

        <div className="bg-[#141414] border border-[#27272A] rounded-xl p-5 sm:p-6">
          <h3 className="text-sm font-mono text-blade-text-muted uppercase tracking-wider mb-6 flex items-center gap-2">
            <Activity className="w-4 h-4" /> Background activity
          </h3>
          <div className="grid grid-cols-1 md:grid-cols-3 gap-6">
            <div className="p-4 rounded-lg bg-[#1E1E1E] border border-[#27272A]">
              <div className="flex items-center gap-2 mb-2 text-rose-500">
                <Scale className="w-5 h-5" />
                <h4 className="font-bold text-sm">Price Negotiator</h4>
              </div>
              <p className="text-xs text-blade-text-muted font-mono mb-3">Active Pricing Sessions</p>
              <div className="text-2xl font-mono text-blade-text-primary pb-5 leading-normal">
                {swarmStats.active_negotiation_sessions} <span className="text-xs text-blade-text-muted">sessions</span>
              </div>
{isMerchantAdmin && (
              <button
                aria-label="Flush Negotiator State"
                onClick={handleFlushNegotiator}
                disabled={isFlushing}
                className="mt-3 blade-btn-primary text-xs flex items-center gap-1.5 disabled:opacity-50 disabled:cursor-not-allowed"
              >
                {isFlushing ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : null}
                {isFlushing ? 'Flushing...' : 'Flush State'}
              </button>
)}
            </div>
            
            <div className="p-4 rounded-lg bg-[#1E1E1E] border border-[#27272A]">
              <div className="flex items-center gap-2 mb-2 text-orange-500">
                <RotateCcw className="w-5 h-5" />
                <h4 className="font-bold text-sm">Refund Safety Net</h4>
              </div>
              <p className="text-xs text-blade-text-muted font-mono mb-3">Payments waiting to be undone</p>
              <div className="text-2xl font-mono text-blade-text-primary pb-5 leading-normal">
                {swarmStats.pending_reversals} <span className="text-xs text-blade-text-muted">payments</span>
              </div>
{isMerchantAdmin && (
              <button
                aria-label="Force Sync Saga Rollback"
                onClick={handleForceSync}
                disabled={isSyncing}
                className="mt-3 blade-btn-primary text-xs flex items-center gap-1.5 disabled:opacity-50 disabled:cursor-not-allowed"
              >
                {isSyncing ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : null}
                {isSyncing ? 'Syncing...' : 'Force Sync'}
              </button>
)}
            </div>

            <div className="p-4 rounded-lg bg-[#1E1E1E] border border-[#27272A]">
              <div className="flex items-center gap-2 mb-2 text-blue-500">
                <Key className="w-5 h-5" />
                <h4 className="font-bold text-sm">Scheduled Payments Agent</h4>
              </div>
              <p className="text-xs text-blade-text-muted font-mono mb-3">Scheduled payments waiting</p>
              <div className="text-2xl font-mono text-blade-text-primary pb-5 leading-normal">
                {swarmStats.recurring_mandates_count} <span className="text-xs text-blade-text-muted">jobs</span>
              </div>
{isMerchantAdmin && (
              <button
                aria-label="Execute Batch Mandates"
                onClick={handleExecuteBatch}
                disabled={isBatching}
                className="mt-3 blade-btn-primary text-xs flex items-center gap-1.5 disabled:opacity-50 disabled:cursor-not-allowed"
              >
                {isBatching ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : null}
                {isBatching ? 'Executing...' : 'Execute Batch'}
              </button>
)}
            </div>
          </div>
        </div>

      </main></div></div>);}

