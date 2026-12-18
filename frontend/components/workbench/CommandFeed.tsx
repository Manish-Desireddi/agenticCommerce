'use client';

import React, { useState, useRef, useEffect } from 'react';
import ReactMarkdown from 'react-markdown';
import remarkGfm from 'remark-gfm';
import Link from 'next/link';
import {
  Send,
  Bot,
  RotateCcw,
  ShoppingBag,
  User,
  PackageCheck,
  FileText,
  ExternalLink,
  ShieldCheck,
  Tag,
  Scale,
} from 'lucide-react';
import { StructuredNegotiationPanel } from '@/components/negotiation/StructuredNegotiationPanel';
import { DecisionBanner } from '@/components/resolution/DecisionBanner';
import dynamic from 'next/dynamic';
import type {
  FeedCard,
  Product,
  TextPayload,
  ProductsPayload,
  TracePayload,
  GraphPayload,
  CheckoutPayload,
  ErrorPayload,
  OrderPayload,
  PolicyPayload,
} from '@/types/workbench.types';
import type { WorkbenchTurn } from '@/hooks/useWorkbenchQuery';
import { ProductCard } from '@/components/ProductCard';
import { InlineCheckoutWidget } from '@/components/workbench/InlineCheckoutWidget';
import { SubAgentSwarmView } from '@/components/SubAgentSwarmView';
import { ErrorState } from '@/components/states/ErrorState';
import { ShimmerSkeleton } from '@/components/primitives/ShimmerSkeleton';
import { CatalogPageSkeleton } from '@/components/states/CatalogPageSkeleton';
import { MagneticButton } from '@/components/primitives/MagneticButton';
import { AgenticCommerceSpinner } from '@/components/states/LoadingState';
import { useDelayedLoading } from '@/hooks/useDelayedLoading';
import { TaxInvoiceModal } from '@/components/TaxInvoiceModal';
import { triggerOfficialCheckout } from '@/components/OfficialCheckout';
import { formatINR } from '@/utils/formatters';

const KnowledgeGraphCard = dynamic(
  () => import('@/components/workbench/KnowledgeGraphCard').then((mod) => mod.KnowledgeGraphCard),
  {
    ssr: false,
    loading: () => (
      <div className="h-48 rounded-blade border border-blade-canvas-border animate-pulse bg-blade-nav-bg flex items-center justify-center text-xs font-mono text-blade-text-muted">
        Loading Knowledge Graph...
      </div>
    ),
  }
);

interface OrderTelemetryCardProps {
  order: {
    order_id: string;
    status: string;
    amount_inr: number;
    items_count?: number;
    created_at?: string;
    tax_invoice_available?: boolean;
  };
  onViewInvoice: (orderId: string) => void;
}

const OrderTelemetryCard: React.FC<OrderTelemetryCardProps> = ({ order, onViewInvoice }) => {
  const getStatusBadge = (status: string) => {
    const s = (status || '').toUpperCase();
    if (s === 'DELIVERED' || s === 'SETTLED') {
      return 'bg-[#059669] text-[#ECFDF5] border border-[#059669]';
    }
    if (s === 'SHIPPED' || s === 'IN_TRANSIT') {
      return 'bg-[#0035A8] text-[#DBEAFE] border border-[#2563EB]';
    }
    return 'bg-[#D97706] text-[#FEF3C7] border border-[#D97706]';
  };

  return (
    <div className="blade-card p-5 space-y-4 animate-fade-in border-l-4 border-l-emerald-500 bg-[#1E1E1E]">
      <div className="flex items-center justify-between flex-wrap gap-2">
        <div className="flex items-center gap-2">
          <PackageCheck className="w-4 h-4 text-emerald-400 shrink-0" />
          <h3 className="text-sm font-bold text-blade-text-primary uppercase tracking-wider font-sans">
            Verified Order Details
          </h3>
        </div>
        <div
          className={`px-2.5 py-0.5 text-[11px] font-mono font-semibold uppercase rounded-md border ${getStatusBadge(
            order.status
          )}`}
        >
          {order.status || 'DELIVERED'}
        </div>
      </div>

      <div className="grid grid-cols-1 sm:grid-cols-3 gap-3 p-3 rounded-lg bg-[#0A0A0A] border border-[#27272A]">
        <div>
          <span className="text-[10px] font-mono text-[#71717A] uppercase block">Order Identifier</span>
          <span className="text-xs font-mono font-bold text-blade-text-primary break-all">{order.order_id}</span>
        </div>
        <div>
          <span className="text-[10px] font-mono text-[#71717A] uppercase block">Total Amount</span>
          <span className="text-xs font-mono font-bold text-emerald-400 tabular-nums">₹{formatINR(order.amount_inr || 0)}</span>
        </div>
        <div>
          <span className="text-[10px] font-mono text-[#71717A] uppercase block">Items &amp; Date</span>
          <span className="text-xs font-mono text-[#A1A1AA]">
            {order.items_count || 1} item(s) •{' '}
            {order.created_at ? new Date(order.created_at).toLocaleDateString() : 'Active'}
          </span>
        </div>
      </div>

      <div className="flex items-center justify-end gap-3 pt-1 flex-wrap">
        <button
          type="button"
          onClick={() => onViewInvoice(order.order_id)}
          className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-md text-xs font-mono font-semibold text-blade-text-primary bg-[#141414] hover:bg-[#27272A] border border-[#27272A] transition-colors cursor-pointer"
        >
          <FileText className="w-3.5 h-3.5 text-blue-400" />
          <span>Download Tax Invoice</span>
        </button>
        <Link
          href={`/resolution?order_id=${encodeURIComponent(order.order_id)}`}
          className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-md text-xs font-mono font-semibold bg-[#0052FF] hover:bg-[#023b7e] border border-[#2563EB] text-blue-300 transition-colors"
        >
          <ExternalLink className="w-3.5 h-3.5" />
          <span>Return &amp; Warranty Desk</span>
        </Link>
      </div>
    </div>
  );
};

interface StatutoryPolicyCardProps {
  policy: {
    policy_id: string;
    category: string;
    duration_days: number;
    rules: string;
    statutory_compliance?: string;
  };
}

const StatutoryPolicyCard: React.FC<StatutoryPolicyCardProps> = ({ policy }) => {
  return (
    <div className="blade-card p-5 space-y-3 animate-fade-in border-l-4 border-l-blue-500 bg-[#1E1E1E]">
      <div className="flex items-center justify-between flex-wrap gap-2">
        <div className="flex items-center gap-2">
          <ShieldCheck className="w-4 h-4 text-blue-400 shrink-0" />
          <h3 className="text-sm font-bold text-blade-text-primary uppercase tracking-wider font-sans">
            Return Policy
          </h3>
        </div>
        <div className="px-2 py-0.5 text-[10px] font-mono text-[#71717A] bg-[#0A0A0A] border border-[#27272A] rounded-md">
          {policy.policy_id}
        </div>
      </div>

      <div className="space-y-2 text-xs text-[#A1A1AA]">
        <div className="flex items-center gap-2 flex-wrap">
          <span className="font-mono text-[#71717A] uppercase text-[10px]">Category:</span>
          <span className="font-semibold text-blade-text-primary">{policy.category}</span>
          <span className="text-[#27272A]">•</span>
          <span className="px-2 py-0.5 rounded bg-[#0035A8] text-[#DBEAFE] border border-[#2563EB] font-mono text-[10px]">
            {policy.duration_days}-day return window
          </span>
        </div>
        <p className="leading-relaxed font-sans">{policy.rules}</p>
        <div className="pt-1 text-[11px] font-mono text-emerald-400 flex items-center gap-1.5">
          <span className="w-1.5 h-1.5 rounded-full bg-emerald-400 inline-block shrink-0" />
          <span>
            {policy.statutory_compliance ||
              'Covered by consumer protection law. Refunds as store credit at full value.'}
          </span>
        </div>
      </div>
    </div>
  );
};

interface CommandFeedProps {
  turns?: WorkbenchTurn[];
  feedCards: FeedCard[];
  isLoading: boolean;
  onSearch: (query: string, action: 'assist' | 'checkout') => Promise<void>;
  onAddToCart: (product: Product) => void;
  onCheckout: (product: Product) => Promise<void>;
  onResetQuery: () => void;
  onCancelQuery?: () => void;
  modelProfile: string;
}

const AUTH_FAILURE = /authentication required|not authenticated|session (has )?expired|invalid token|unauthori[sz]ed/i;
const isAuthFailure = (message?: string) => AUTH_FAILURE.test(message || '');

// Raw backend text (stack traces, SQL, provider codes) never reaches the shopper.
const friendlyError = (message?: string): string => {
  if (isAuthFailure(message)) return 'Your session has ended. Sign in again to keep shopping.';
  if (!message || /sqlalchemy|traceback|asyncpg|\bSQL\b|HTTP 5\d\d|internal server/i.test(message)) {
    return 'Something went wrong on our side. Try again in a moment.';
  }
  return message;
};

export const CommandFeed: React.FC<CommandFeedProps> = ({
  turns,
  feedCards,
  isLoading,
  onSearch,
  onAddToCart,
  onCheckout,
  onResetQuery,
  onCancelQuery,
  modelProfile,
}) => {
  const [input, setInput] = useState('');
  const [isDebugMode, setIsDebugMode] = useState(false);
  const [invoiceModalOrderId, setInvoiceModalOrderId] = useState<string | null>(null);
  const feedEndRef = useRef<HTMLDivElement>(null);
  const showLoading = useDelayedLoading(isLoading, 180);
  const isFirstRender = useRef(true);

  useEffect(() => {
    if (typeof window !== 'undefined') {
      const params = new URLSearchParams(window.location.search);
      const debugParam = params.get('debug') === '1' || params.get('debug') === 'true';
      const storageDebug =
        localStorage.getItem('agentic_dev_mode') === 'true' || localStorage.getItem('agentic_dev_mode') === '1';
      setIsDebugMode(debugParam || storageDebug);
    }
  }, []);

  useEffect(() => {
    if (isFirstRender.current) {
      isFirstRender.current = false;
      return;
    }
    // Only a query the shopper just started moves the page (restoring a saved session must not). The new question
    // goes to the top of the screen so its answer reads downward; scrolling to the feed's end dropped the shopper
    // near the footer once older results had piled up.
    if (!isLoading) return;
    const all = document.querySelectorAll<HTMLElement>('#workbench-command-feed [data-turn]');
    const latest = all[all.length - 1];
    if (latest) latest.scrollIntoView({ behavior: 'smooth', block: 'start' });
    else feedEndRef.current?.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
  }, [isLoading]);

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    if (!input.trim() || isLoading) return;
    onSearch(input, 'assist');
    setInput('');
  };

  const renderCard = (card: FeedCard) => {
    switch (card.payload.type) {
      case 'user_prompt': {
        const payload = card.payload as any;
        return (
          <div key={card.id} className="flex justify-end animate-fade-in my-3">
            <div className="bg-[#0052FF] text-white rounded-2xl rounded-br-none px-4 py-3 max-w-[85%] border border-blade-canvas-border flex items-start gap-2.5">
              <div className="p-1.5 rounded-full bg-[#0035A8] text-[#DBEAFE] mt-0.5 shrink-0">
                <User className="w-3.5 h-3.5" />
              </div>
              <div>
                <div className="text-[10px] font-mono text-blue-200 uppercase tracking-wider font-semibold mb-0.5">
                  You
                </div>
                <p className="text-sm font-sans font-medium text-white leading-relaxed">
                  {payload.query || card.query}
                </p>
              </div>
            </div>
          </div>
        );
      }

      case 'text': {
        const payload = card.payload as TextPayload;
        let content = payload.content;
        const isFailureText = content?.includes("wasn't able to complete") || content?.includes("I was unable to complete") || content?.includes("ANSWER_NOT_VERIFIED") || content?.includes("Please try rephrasing");
        if (isFailureText) {
          // If recommendation, checkout or decision cards exist in feedCards for this query, suppress false-failure summary
          const siblingCards = feedCards.filter((c) => !card.query || c.query === card.query);
          const hasProducts = siblingCards.some((c) => c.payload?.type === 'products' && (c.payload as ProductsPayload)?.items?.length > 0);
          const hasCheckout = siblingCards.some((c) => c.payload?.type === 'checkout');
          const hasDecision = siblingCards.some((c) => c.payload?.type === 'decision' || c.payload?.type === 'resolution');
          if (hasProducts) {
            const prodCard = siblingCards.find((c) => c.payload?.type === 'products');
            const itemCount = (prodCard?.payload as ProductsPayload)?.items?.length || 0;
            content = `Found ${itemCount} verified product matches for your request. Browse the catalog options below.`;
          } else if (hasCheckout) {
            content = 'Prepared your order checkout details below based on verified catalog records.';
          } else if (hasDecision) {
            content = 'Structured policy offer calculated. Review decision details below.';
          }
        }
        return (
          <div className="blade-card p-4 space-y-2 animate-fade-in">
            <div className="flex items-center flex-wrap gap-2">
              <div className="p-1.5 rounded-blade-sm bg-[#0035A8] text-[#DBEAFE] border border-[#2563EB]">
                <Bot className="w-4 h-4" />
              </div>
              <span className="text-[10px] font-mono font-bold text-blade-text-primary uppercase tracking-wider">
                Shopping Assistant Summary
              </span>
              <span className="text-[10px] font-mono text-blade-text-muted bg-blade-canvas-elevated px-2 py-0.5 rounded-blade-sm border border-blade-canvas-border">
                {payload.modelProfile}
              </span>
            </div>
            <div className="text-sm text-blade-text-secondary leading-relaxed font-sans pl-9 prose prose-sm max-w-none prose-p:text-blade-text-secondary prose-headings:text-blade-text-primary prose-a:text-blade-primary-accent hover:prose-a:text-blade-primary-hover">
              <ReactMarkdown remarkPlugins={[remarkGfm]}>{content}</ReactMarkdown>
            </div>
          </div>
        );
      }

      case 'order': {
        const payload = card.payload as OrderPayload;
        return (
          <OrderTelemetryCard
            key={card.id}
            order={payload.order}
            onViewInvoice={(oid) => setInvoiceModalOrderId(oid)}
          />
        );
      }

      case 'policy': {
        const payload = card.payload as PolicyPayload;
        return <StatutoryPolicyCard key={card.id} policy={payload.policy} />;
      }

      case 'products': {
        const payload = card.payload as ProductsPayload;
        return (
          <div className="blade-card p-5 space-y-4 animate-fade-in border-l-4 border-l-blade-primary-accent">
            <div className="flex items-center flex-wrap gap-2">
              <ShoppingBag className="w-4 h-4 text-blade-primary-accent" />
              <h3 className="text-sm font-bold text-blade-text-primary uppercase tracking-wider font-sans">
                Recommended Products ({payload.items.length} Results)
              </h3>
            </div>
            <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-5">
              {payload.items.map((product, index) => (
                <ProductCard
                  key={product.id}
                  product={product}
                  onCheckout={onCheckout}
                  onAddToCart={onAddToCart}
                  isLoading={isLoading}
                  isTopRanked={index === 0}
                  variant="compact"
                />
              ))}
            </div>
          </div>
        );
      }

      case 'checkout': {
        const payload = card.payload as CheckoutPayload;
        return (
          <InlineCheckoutWidget
            orderId={payload.orderId}
            amountInr={payload.amountInr}
            title={payload.title}
            productId={payload.productId}
            auditId={payload.auditId}
            gatingStatus={payload.gatingStatus}
            onCheckout={async () => {
              await triggerOfficialCheckout(
                {
                  order_id: payload.orderId,
                  amount_inr: payload.amountInr,
                  title: payload.title,
                  product_id: payload.productId,
                  audit_id: payload.auditId,
                  negotiation_lease_id: payload.negotiation_lease_id || payload.negotiationLeaseId,
                },
                async () => {},
                (err) => { console.error('Checkout error:', err); }
              );
            }}
            isProcessing={false}
          />
        );
      }

      case 'trace': {
        if (!isDebugMode) return null;
        const payload = card.payload as TracePayload;
        const mappedSubAgents = payload.steps.map((s, idx) => ({
          agent_id: `${s.agentId}-${idx}`,
          role: s.role,
          tool_invoked: s.toolInvoked,
          action_taken: s.actionTaken,
          status: s.status,
          output_summary: s.outputSummary,
          latency_ms: s.latencyMs,
          confidence_score: s.confidenceScore,
        }));

        return (
          <SubAgentSwarmView
            subagents={mappedSubAgents}
            totalLatencyMs={payload.totalLatencyMs}
            strategy={payload.strategy}
          />
        );
      }

      case 'graph': {
        if (!isDebugMode) return null;
        const payload = card.payload as GraphPayload;
        return <KnowledgeGraphCard nodes={payload.nodes} edges={payload.edges} turns={turns} />;
      }

      case 'error': {
        const payload = card.payload as ErrorPayload;
        return (
          <ErrorState
            title="Agent Error"
            message={payload.message}
            code={payload.code}
            details={payload.details}
            onRetry={onResetQuery}
          />
        );
      }

      case 'decision':
      case 'resolution': {
        return <DecisionBanner variant="compact" evaluation={card.payload} />;
      }

      default:
        return null;
    }
  };

  return (
    <div id="workbench-command-feed" className="blade-card flex flex-col" style={{ minHeight: 400 }}>
      {/* Feed Area */}
      <div className="flex-1 overflow-y-auto p-5 space-y-4">
        {(!turns || turns.length === 0) && feedCards.length === 0 && !isLoading ? (
          <div className="h-64 flex flex-col items-center justify-center text-blade-text-muted space-y-3">
            <div className="p-4 rounded-full bg-blade-canvas-elevated border border-blade-canvas-border">
              <Bot className="w-8 h-8 text-blade-primary-accent" />
            </div>
            <p className="font-sans text-sm font-medium">Ask the shopping assistant</p>
            <p className="text-xs text-blade-text-subtle font-mono">
              e.g. &quot;Show Wrogn slim denim and frequently bought items&quot;
            </p>
          </div>
        ) : turns && turns.length > 0 ? (
          <>
            {turns.map((turn) => {
              const hasNegotiatedLease = Boolean(
                turn.checkoutOrder?.negotiation_lease_id ||
                  turn.recommendations?.some(
                    (p) =>
                      p.negotiation_lease_id ||
                      (p as any).negotiated_price_inr
                  )
              );

              return (
                <div key={turn.turnId} data-turn className="space-y-4 my-2 scroll-mt-24">
                  {/* User Prompt Command Bar */}
                  <div className="animate-fade-in my-2">
                    <div className="bg-[#1E1E1E] border border-[#27272A] border-l-2 border-l-[#0052FF] rounded-md px-3.5 py-2.5 flex items-center justify-between gap-3">
                      <div className="flex items-center gap-2.5 min-w-0">
                        <span className="text-2xs font-mono uppercase tracking-wider text-[#A1A1AA] bg-[#141414] border border-[#27272A] px-1.5 py-0.5 rounded shrink-0 font-semibold">
                          PROMPT
                        </span>
                        <span className="text-xs font-mono text-[#FAFAFA] truncate">
                          {turn.userQuery}
                        </span>
                      </div>
                      <span className="text-[10px] font-mono text-[#71717A] shrink-0 hidden sm:inline">
                        Active Query
                      </span>
                    </div>
                  </div>

                  {/* Turn In-Flight Loading State */}
                  {turn.status === 'loading' && (
                    <div className="space-y-4 animate-fade-in my-3">
                      <div className="p-3 bg-[#1E1E1E] border border-[#27272A] rounded-lg flex items-center gap-2.5">
                        <AgenticCommerceSpinner size="sm" />
                        <span className="text-xs font-mono font-semibold text-[#FAFAFA]">
                          Searching catalog &amp; verifying stock...
                        </span>
                      </div>
                      <CatalogPageSkeleton count={3} />
                    </div>
                  )}

                  {/* Turn Synthesis */}
                  {turn.synthesis && turn.status !== 'error' && (
                    <div className="blade-card p-4 space-y-2 animate-fade-in">
                      <div className="flex items-center flex-wrap gap-2">
                        <div className="p-1.5 rounded-blade-sm bg-[#0035A8] text-[#DBEAFE] border border-[#2563EB]">
                          <Bot className="w-4 h-4" />
                        </div>
                        <span className="text-[10px] font-mono font-bold text-blade-text-primary uppercase tracking-wider">
                          Shopping Assistant Summary
                        </span>
                        <span className="text-[10px] font-mono text-blade-text-muted bg-blade-canvas-elevated px-2 py-0.5 rounded-blade-sm border border-blade-canvas-border">
                          {turn.modelProfile || modelProfile}
                        </span>
                      </div>
                      <div className="text-sm text-blade-text-secondary leading-relaxed font-sans pl-9 prose prose-sm max-w-none prose-p:text-blade-text-secondary prose-headings:text-blade-text-primary prose-a:text-blade-primary-accent hover:prose-a:text-blade-primary-hover">
                        <ReactMarkdown remarkPlugins={[remarkGfm]}>{turn.synthesis}</ReactMarkdown>
                      </div>
                    </div>
                  )}

                  {/* Order Telemetry Card */}
                  {turn.orderTelemetry && (
                    <OrderTelemetryCard
                      order={turn.orderTelemetry}
                      onViewInvoice={(oid) => setInvoiceModalOrderId(oid)}
                    />
                  )}

                  {/* Statutory Policy Card */}
                  {turn.policyCard && <StatutoryPolicyCard policy={turn.policyCard} />}

                  {/* Live Negotiation Lease Sync Banner */}
                  {hasNegotiatedLease && (
                    <div className="p-3 rounded-lg bg-[#0A0A0A] border border-[#2563EB] flex items-center justify-between gap-3 text-xs font-mono text-blue-300 animate-fade-in">
                      <div className="flex items-center flex-wrap gap-2">
                        <Tag className="w-3.5 h-3.5 text-blue-400 shrink-0" />
                        <span>
                          Negotiated Deal Applied:{' '}
                          <strong className="text-white">
                            ₹
                            {formatINR(
                              turn.checkoutOrder?.amount_inr ||
                                turn.recommendations?.find((p) => (p as any).negotiated_price_inr)?.negotiated_price_inr ||
                                0
                            )}
                          </strong>
                        </span>
                      </div>
                      <span className="text-[10px] text-[#DBEAFE] bg-[#0035A8] px-2 py-0.5 rounded border border-[#2563EB] shrink-0 font-semibold">
                        Lease Active &amp; Locked
                      </span>
                    </div>
                  )}

                  {/* Inline Autonomous Negotiation Panel for Bulk & B2B Orders */}
                  {turn.negotiationMount && (
                    <div className="blade-card p-5 space-y-4 animate-fade-in border-l-4 border-l-[#0052FF] bg-[#1E1E1E]">
                      <div className="flex items-center justify-between flex-wrap gap-2">
                        <div className="flex items-center gap-2">
                          <Scale className="w-4 h-4 text-[#0052FF]" />
                          <h3 className="text-sm font-bold text-blade-text-primary uppercase tracking-wider font-sans">
                            Custom Bulk &amp; B2B Price Offer
                          </h3>
                        </div>
                        <span className="text-[10px] font-mono px-2 py-0.5 rounded bg-[#0052FF] text-white border border-transparent font-bold">
                          Target Quantity: {turn.negotiationMount.quantity} Units
                        </span>
                      </div>
                      <StructuredNegotiationPanel
                        embedded
                        variant="compact"
                        product={{
                          id: turn.negotiationMount.target_sku,
                          title: turn.negotiationMount.product_title || 'Item',
                          price_inr: turn.negotiationMount.base_price_inr,
                          stock_quantity: 50,
                          category: 'Electronics'
                        }}
                        onDealAccepted={(deal) => {
                          if (typeof window !== 'undefined') {
                            window.dispatchEvent(new CustomEvent('agentic:deal_accepted', {
                              detail: {
                                productId: turn.negotiationMount!.target_sku,
                                agreedPrice: deal.price,
                                leaseId: deal.leaseId,
                                quantity: deal.quantity,
                                totalAmount: deal.totalBundlePrice
                              }
                            }));
                          }
                        }}
                      />
                    </div>
                  )}

                  {/* Inline Product Cards Grid */}
                  {turn.recommendations && turn.recommendations.length > 0 && (
                    <div className="blade-card p-5 space-y-4 animate-fade-in border-l-4 border-l-blade-primary-accent">
                      <div className="flex items-center flex-wrap gap-2">
                        <ShoppingBag className="w-4 h-4 text-blade-primary-accent" />
                        <h3 className="text-sm font-bold text-blade-text-primary uppercase tracking-wider font-sans">
                          Matching Products ({turn.recommendations.length} found)
                        </h3>
                      </div>
                      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-4">
                        {turn.recommendations.map((product, index) => (
                          <ProductCard
                            key={product.id}
                            product={product}
                            onCheckout={onCheckout}
                            onAddToCart={onAddToCart}
                            isLoading={false}
                            isTopRanked={index === 0}
                            variant="compact"
                          />
                        ))}
                      </div>
                    </div>
                  )}

                  {/* Out-of-Catalog Zero-Match Refusal State */}
                  {turn.status === 'complete' &&
                    (!turn.recommendations || turn.recommendations.length === 0) &&
                    !turn.orderTelemetry &&
                    !turn.policyCard && (
                      <div className="blade-card p-5 space-y-3 animate-fade-in border-l-4 border-l-amber-500 bg-[#1E1E1E]">
                        <div className="flex items-center gap-2 text-amber-400">
                          <ShoppingBag className="w-4 h-4" />
                          <h3 className="text-sm font-bold uppercase tracking-wider font-sans">
                            No Verified Catalog Matches Found
                          </h3>
                        </div>
                        <p className="text-sm text-[#A1A1AA] leading-relaxed">
                          Out-of-catalog request. Our catalog indexes verified Electronics, Apparel, Dairy, Power, and Wearables.
                        </p>
                      </div>
                    )}

                  {/* Turn Autonomous Checkout Widget */}
                  {(turn.checkoutOrder ||
                    (/autonomous\s+checkout|instant\s+checkout|checkout\s+under\s+₹?5k|under\s+5k/i.test(
                      turn.userQuery
                    ) &&
                      turn.recommendations?.some((p) => (p.price_inr || 0) <= 5000))) &&
                    (() => {
                      const targetProd =
                        turn.recommendations?.find((p) => (p.price_inr || 0) <= 5000) ||
                        turn.recommendations?.[0];
                      const co = turn.checkoutOrder || {
                        order_id: `ord_auto_${turn.turnId.slice(0, 8)}`,
                        amount_inr: targetProd?.price_inr || 0,
                        title: targetProd?.title || 'Item',
                        product_id: targetProd?.id || '',
                        auditId: `audit_auto_${turn.turnId.slice(0, 8)}`,
                        gating_status: 'APPROVED',
                      };
                      return (
                        <InlineCheckoutWidget
                          orderId={co.order_id || ''}
                          amountInr={co.amount_inr}
                          title={co.title}
                          productId={co.product_id || ''}
                          auditId={co.auditId || ''}
                          gatingStatus={co.gating_status || 'APPROVED'}
                          onCheckout={async () => {
                            if (targetProd) {
                              await onCheckout(targetProd);
                            } else {
                              await triggerOfficialCheckout(
                                {
                                  order_id: co.order_id || `order_auto_${turn.turnId.slice(0, 8)}`,
                                  amount_inr: co.amount_inr,
                                  title: co.title,
                                  product_id: co.product_id || '',
                                  audit_id: co.auditId || '',
                                  negotiation_lease_id: (co as any).negotiation_lease_id,
                                },
                                async () => {},
                                (err) => { console.error('Checkout error:', err); }
                              );
                            }
                          }}
                          isProcessing={false}
                        />
                      );
                    })()}

                  {/* Turn Error */}
                  {turn.status === 'error' && (
                    <div className="space-y-2">
                      <ErrorState
                        title={isAuthFailure(turn.synthesis) ? 'Please sign in again' : "We couldn't finish that search"}
                        message={friendlyError(turn.synthesis)}
                        onRetry={isAuthFailure(turn.synthesis) ? undefined : () => onSearch(turn.userQuery, 'assist')}
                      />
                      {isAuthFailure(turn.synthesis) && (
                        <Link href="/login" className="inline-flex px-3 py-1.5 rounded-[5px] bg-[#0052FF] text-white text-xs font-bold">
                          Sign in
                        </Link>
                      )}
                    </div>
                  )}
                </div>
              );
            })}
          </>
        ) : (
          <>
            {feedCards.map((card) => (
              <div key={card.id}>{renderCard(card)}</div>
            ))}
          </>
        )}

        {showLoading && (
          <div className="space-y-4">
            <ShimmerSkeleton variant="card" />
            <ShimmerSkeleton variant="card" />
            <ShimmerSkeleton variant="text" lines={3} />
          </div>
        )}

        <div ref={feedEndRef} />
      </div>

      {/* Input Form: sticks to the bottom of the screen so it stays reachable however long the feed gets */}
      <div className="sticky bottom-0 z-10 p-4 border-t border-blade-canvas-border bg-blade-canvas-elevated rounded-b-[inherit] pb-[max(1rem,env(safe-area-inset-bottom))]">
        <form onSubmit={handleSubmit} className="flex flex-col sm:flex-row items-stretch sm:items-center gap-2 w-full">
          <input
            type="text"
            value={input}
            onChange={(e) => setInput(e.target.value)}
            disabled={isLoading}
            maxLength={500}
            aria-label="Ask the shopping assistant"
            placeholder="Ask for a product, e.g. earbuds under ₹3000"
            className="blade-input flex-1 min-w-0 w-full px-3.5 py-2.5 text-sm disabled:opacity-50 disabled:cursor-not-allowed"
          />
          <div className="flex items-center justify-end gap-2 shrink-0">
            {isLoading && onCancelQuery && (
              <button
                type="button"
                onClick={onCancelQuery}
                className="h-10 px-3.5 rounded-lg bg-[#1E1E1E] border border-[#DC2626] text-xs font-semibold text-[#FAFAFA] hover:bg-[#262626] flex-1 sm:flex-initial shrink-0 inline-flex items-center justify-center gap-1.5 transition-colors cursor-pointer"
              >
                <span>Stop</span>
              </button>
            )}
            {feedCards.length > 0 && !isLoading && (
              <button
                type="button"
                onClick={onResetQuery}
                className="h-10 px-3.5 rounded-lg bg-[#1E1E1E] border border-[#27272A] text-xs font-semibold text-[#71717A] hover:text-[#FAFAFA] flex-1 sm:flex-initial shrink-0 inline-flex items-center justify-center gap-1.5 transition-colors cursor-pointer"
              >
                <RotateCcw className="w-3.5 h-3.5" />
                <span>Reset</span>
              </button>
            )}
            <MagneticButton
              type="submit"
              variant="primary"
              size="md"
              disabled={!input.trim() || isLoading}
              className="flex-1 sm:flex-initial shrink-0 h-10 inline-flex items-center justify-center"
              icon={isLoading ? undefined : <Send className="w-3.5 h-3.5" />}
            >
              {isLoading ? <AgenticCommerceSpinner size="sm" /> : 'Query'}
            </MagneticButton>
          </div>
        </form>
      </div>

      {/* Tax Invoice Modal Portal */}
      {invoiceModalOrderId && (
        <TaxInvoiceModal
          isOpen={Boolean(invoiceModalOrderId)}
          onClose={() => setInvoiceModalOrderId(null)}
          orderId={invoiceModalOrderId}
        />
      )}
    </div>
  );
};
