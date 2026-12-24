'use client';

import React, { useState, useEffect, useRef } from 'react';
import dynamic from 'next/dynamic';
import { useRouter } from 'next/navigation';
import { ChevronDown, ChevronUp, ShieldCheck } from 'lucide-react';
import { CartDrawer } from '@/components/CartDrawer';
import { AuditTrail } from '@/components/AuditTrail';
import { ErrorState } from '@/components/states/ErrorState';
import { useConfig } from '@/context/ConfigContext';
import { AutonomousSettlementModal } from '@/components/AutonomousSettlementModal';

import { WorkbenchProvider, useWorkbenchContext } from '@/context/WorkbenchContext';
import { HeroBanner } from '@/components/HeroBanner';
import { ModelStatusLink } from '@/components/ModelStatusLink';
import { CommandFeed } from '@/components/workbench/CommandFeed';
import { TelemetryHUD } from '@/components/TelemetryHUD';
import { SubAgentSwarmView } from '@/components/SubAgentSwarmView';
import { useTelemetry } from '@/hooks/useTelemetry';
import { trackEvent } from '@/utils/analytics';

const KnowledgeGraphCard = dynamic(
  () => import('@/components/workbench/KnowledgeGraphCard').then((mod) => mod.KnowledgeGraphCard),
  {
    ssr: false,
    loading: () => (
      <div className="w-full h-80 bg-[#1E1E1E] border border-[#27272A] rounded-xl flex items-center justify-center text-xs text-[#71717A]">
        Loading interactive knowledge graph...
      </div>
    ),
  }
);

const AuditLedgerChart = dynamic(
  () => import('@/components/workbench/AuditLedgerChart').then((mod) => mod.AuditLedgerChart),
  {
    ssr: false,
    loading: () => (
      <div className="w-full h-64 bg-[#1E1E1E] border border-[#27272A] rounded-xl flex items-center justify-center text-xs text-[#71717A]">
        Loading audit metrics...
      </div>
    ),
  }
);

function AICommerceWorkbench() {
  const router = useRouter();
  const [chartView, setChartView] = useState(false);
  const [isTelemetryDrawerOpen, setIsTelemetryDrawerOpen] = useState(false);
  const [isDebugMode, setIsDebugMode] = useState(false);
  const [showTelemetry, setShowTelemetry] = useState(false);

  useEffect(() => {
    if (typeof window !== 'undefined') {
      const params = new URLSearchParams(window.location.search);
      const debugParam = params.get('debug') === '1' || params.get('debug') === 'true';
      const storageDebug = localStorage.getItem('agentic_dev_mode') === 'true' || localStorage.getItem('agentic_dev_mode') === '1';
      setIsDebugMode(debugParam || storageDebug);
      const storageTelem = localStorage.getItem('agentic_show_telemetry') === 'true';
      setShowTelemetry(storageTelem);
      (window as any).__AGENTIC_SHOW_TELEMETRY__ = storageTelem;
    }
  }, []);

  const handleToggleTelemetry = () => {
    setShowTelemetry((prev) => {
      const next = !prev;
      if (typeof window !== 'undefined') {
        (window as any).__AGENTIC_SHOW_TELEMETRY__ = next;
        localStorage.setItem('agentic_show_telemetry', next ? 'true' : 'false');
      }
      return next;
    });
  };

  const { setIsSettingsOpen } = useConfig();
  const { isOnline } = useTelemetry(true);

  const {
    turns,
    feedCards,
    cartItems,
    auditEntries,
    isLoading,
    isCartOpen,
    latencyMs,
    modelProfile,
    routingStrategy,
    apiError,
    executeQuery,
    addToCart,
    updateCartQuantity,
    removeCartItem,
    initiateCheckout,
    cartCheckout,
    resetQuery,
    cancelQuery,
    toggleCart,
    fetchAuditData,
    settlementOrder,
    setSettlementOrder,
    clearCart,
  } = useWorkbenchContext();


  // The ledger is only rendered in debug mode, so it is only fetched then.
  useEffect(() => {
    if (isDebugMode) fetchAuditData();
  }, [isDebugMode, fetchAuditData]);

  const cartCount = cartItems.reduce((sum, item) => sum + item.quantity, 0);

  // Auto-launch query from scenario launchers / search params (e.g. /?q=... or /?query=...)
  const hasTriggeredInitialQuery = useRef(false);
  useEffect(() => {
    if (typeof window !== 'undefined' && !hasTriggeredInitialQuery.current) {
      const params = new URLSearchParams(window.location.search);
      const initialQuery = params.get('q') || params.get('query');
      if (initialQuery && initialQuery.trim()) {
        hasTriggeredInitialQuery.current = true;
        executeQuery(initialQuery.trim(), 'assist');
      }
    }
  }, [executeQuery]);

  // Listen for agentic:execute_workbench_prompt event
  useEffect(() => {
    if (typeof window !== 'undefined') {
      const handleCustomPrompt = (e: Event) => {
        const ce = e as CustomEvent<{ query: string }>;
        if (ce.detail?.query) {
          executeQuery(ce.detail.query, 'assist');
        }
      };
      window.addEventListener('agentic:execute_workbench_prompt', handleCustomPrompt);
      return () => {
        window.removeEventListener('agentic:execute_workbench_prompt', handleCustomPrompt);
      };
    }
  }, [executeQuery]);

  return (
    <div className="min-h-screen min-h-dvh bg-blade-canvas-bg text-blade-text-primary flex flex-col font-sans">

      <div className="flex-1 flex w-full max-w-[94vw] 2xl:max-w-[1680px] mx-auto px-4 sm:px-8 lg:px-12">
        <main className="flex-1 flex flex-col gap-6 p-4 sm:p-6 lg:p-8 w-full max-w-full overflow-x-clip transition-all duration-300">

          {/* API Error Banner */}
          {/* Inference failures already show on their own turn with a working Retry; the banner is for other faults. */}
          {apiError && apiError.code !== 'AGENT_INFERENCE_ERR' && (
            <ErrorState
              title="FastAPI Integration Alert"
              message={apiError.message}
              code={apiError.code}
              details={apiError.details}
              onRetry={fetchAuditData}
            />
          )}

          <HeroBanner
            onQuickPrompt={(q) => {
              trackEvent('quick_prompt_executed', { query_length: q.length });
              executeQuery(q, 'assist');
            }}
            totalCatalogCount={0}
          />

          <div className="px-4 py-3 bg-[#141414] border border-[#27272A] rounded-xl">
            <ModelStatusLink />
          </div>

          {/* Command Feed (replaces chatbot) */}
          <CommandFeed
            turns={turns}
            feedCards={feedCards}
            isLoading={isLoading}
            onSearch={async (q, action) => {
              trackEvent('workbench_search_triggered', { query_length: q.length, action });
              await executeQuery(q, action);
            }}
            onAddToCart={addToCart}
            onCheckout={initiateCheckout}
            onResetQuery={resetQuery}
            onCancelQuery={cancelQuery}
            modelProfile={modelProfile}
          />

          {/* Workbench Developer Telemetry Toggle */}
          <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3 px-4 py-3 bg-[#141414] border border-[#27272A] rounded-xl">
            <div className="flex items-center gap-2.5">
              <span className="text-xs font-bold text-[#FAFAFA] uppercase tracking-wider font-mono">
                Behind the Scenes: How We Found These
              </span>
              <span className={`text-[10px] font-mono px-2 py-0.5 rounded-full font-bold ${showTelemetry ? 'bg-[#1E1E1E] text-[#A1A1AA] border border-[#27272A]' : 'bg-[#1E1E1E] text-[#71717A] border border-[#27272A]'}`}>
                {showTelemetry ? 'VISIBLE' : 'HIDDEN'}
              </span>
            </div>
            <button
              onClick={handleToggleTelemetry}
              className="text-xs font-mono font-semibold px-3 py-1.5 rounded-blade bg-[#1E1E1E] border border-[#27272A] hover:border-[#0052FF] text-[#FAFAFA] transition-all cursor-pointer"
            >
              {showTelemetry ? 'Hide details' : 'Show how the agents worked'}
            </button>
          </div>

          {/* Mount Live Swarm & Knowledge Graph views when VISIBLE */}
          {showTelemetry && (
            <div className="flex flex-col gap-6 animate-fade-in">
              <SubAgentSwarmView />
              <div className="w-full rounded-xl overflow-hidden border border-[#27272A] bg-[#141414]">
                <KnowledgeGraphCard feedCards={feedCards} hasSearched={turns.length > 0} turns={turns} />
              </div>
            </div>
          )}

          {/* Live Agent X-Ray & Telemetry Drawer (Debug Mode Only) */}
          {isDebugMode && (
            <div className="w-full rounded-xl bg-[#141414] border border-[#27272A] overflow-hidden">
              <button
                onClick={() => setIsTelemetryDrawerOpen(!isTelemetryDrawerOpen)}
                className="w-full flex items-center justify-between p-4 sm:p-5 bg-[#1E1E1E] hover:bg-[#262626] transition-colors text-left cursor-pointer focus:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-[#0052FF]"
                aria-expanded={isTelemetryDrawerOpen}
              >
                <div className="flex items-center gap-3">
                  <div className="w-8 h-8 rounded-lg bg-[#1E1E1E] border border-[#0052FF] flex items-center justify-center text-blade-primary-accent">
                    <ShieldCheck className="w-4 h-4" />
                  </div>
                  <div>
                    <h3 className="text-sm font-bold text-blade-text-primary flex items-center gap-2">
                      Live Agent X-Ray &amp; Telemetry Ledger
                      <span className="text-[10px] font-mono px-2 py-0.5 rounded font-bold bg-[#059669] text-white border border-transparent">
                        {auditEntries.length} Recorded
                      </span>
                    </h3>
                    <p className="text-xs text-blade-text-muted font-mono mt-0.5">
                      Audit log of policy decisions, spend caps and payment rollbacks.
                    </p>
                  </div>
                </div>
                <div className="flex items-center gap-2">
                  <span className="hidden sm:inline text-xs font-mono text-blade-primary-accent font-semibold">
                    {isTelemetryDrawerOpen ? 'Collapse' : 'Expand Ledger'}
                  </span>
                  {isTelemetryDrawerOpen ? (
                    <ChevronUp className="w-4 h-4 text-blade-primary-accent" />
                  ) : (
                    <ChevronDown className="w-4 h-4 text-blade-text-muted" />
                  )}
                </div>
              </button>

              {isTelemetryDrawerOpen && (
                <div className="p-4 sm:p-6 border-t border-[#27272A] space-y-4 animate-fade-in">
                  <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4 border-b border-[#27272A] pb-3">
                    <div>
                      <h4 className="text-xs font-mono font-bold text-blade-text-muted uppercase tracking-wider">
                        Transaction Telemetry &amp; Daily Cap Enforcement
                      </h4>
                    </div>
                    <div className="flex items-center gap-2">
                      <button
                        onClick={() => {
                          trackEvent('audit_view_toggled', { mode: 'list' });
                          setChartView(false);
                        }}
                        className={`text-xs font-mono px-3 py-1 rounded-md transition-all cursor-pointer focus:outline-none focus-visible:ring-2 focus-visible:ring-[#0052FF] ${!chartView
                          ? 'bg-[#0052FF] text-white font-semibold'
                          : 'bg-[#1E1E1E] text-blade-text-muted border border-[#27272A] hover:text-blade-text-primary'
                          }`}
                      >
                        List View
                      </button>
                      <button
                        onClick={() => {
                          trackEvent('audit_view_toggled', { mode: 'chart' });
                          setChartView(true);
                        }}
                        className={`text-xs font-mono px-3 py-1 rounded-md transition-all cursor-pointer focus:outline-none focus-visible:ring-2 focus-visible:ring-[#0052FF] ${chartView
                          ? 'bg-[#0052FF] text-white font-semibold'
                          : 'bg-[#1E1E1E] text-blade-text-muted border border-[#27272A] hover:text-blade-text-primary'
                          }`}
                      >
                        Chart View
                      </button>
                    </div>
                  </div>

                  {chartView ? (
                    <AuditLedgerChart entries={auditEntries} dailyCap={100000} />
                  ) : (
                    <AuditTrail entries={auditEntries} isLoading={isLoading} />
                  )}
                </div>
              )}
            </div>
          )}
        </main>
      </div>

      {/* The cart drawer is mounted once, globally, in AppShell; a second copy here opened two drawers at once. */}

      {/* Telemetry HUD (fixed bottom-right, Debug Mode Only) */}
      {isDebugMode && <TelemetryHUD />}

      {/* Autonomous Settlement Modal */}
      {settlementOrder && (
        <AutonomousSettlementModal
          isOpen={Boolean(settlementOrder)}
          onClose={() => setSettlementOrder(null)}
          order={settlementOrder}
          onSuccess={async (paymentId, orderId, signature) => {
            await fetchAuditData();
            clearCart();
            setSettlementOrder(null);
            router.push('/orders');
          }}
          onFailure={(errMsg) => {
            console.error('Settlement failed:', errMsg);
          }}
        />
      )}
    </div>
  );
}

export default function AICommercePage() {
  return (
    <WorkbenchProvider>
      <AICommerceWorkbench />
    </WorkbenchProvider>
  );
}

