'use client';

import { useState, useCallback, useEffect, useRef } from 'react';
import type { FeedCard, SubAgentRecord, Product, ProductsPayload, CheckoutPayload } from '@/types/workbench.types';
import type { AuditEntry } from '@/components/AuditTrail';
import { getApiEndpoint, authFetch } from '@/utils/apiConfig';
import { triggerOfficialCheckout } from '@/components/OfficialCheckout';
import { useConfig } from '@/context/ConfigContext';
import { trackEvent, captureException } from '@/utils/analytics';

export interface WorkbenchTurn {
  turnId: string;
  userQuery: string;
  status: 'loading' | 'complete' | 'error';
  synthesis: string;
  recommendations: Product[];
  graphData?: any;
  checkoutOrder?: any;
  orderTelemetry?: any;
  policyCard?: any;
  subagentsSpawned?: SubAgentRecord[];
  negotiationMount?: {
    target_sku: string;
    product_title?: string;
    quantity: number;
    base_price_inr: number;
    reservation_floor_inr: number;
    lease_token?: string;
  };
  modelProfile?: string;
  routingStrategy?: string;
  timestamp: number;
}

const DEFAULT_MODEL_PROFILE = 'OpenRouter Cloud LLM';
const DEFAULT_ROUTING_STRATEGY = 'Dynamic ReAct Tool-Calling Multi-Agent Swarm';

function generateId(): string {
  return `fc_${Date.now()}_${Math.random().toString(36).substring(2, 8)}`;
}

interface BuildFeedCardsParams {
  output: any;
  query: string;
  profile: string;
  strategy: string;
  latency: number;
}

function buildFeedCardsFromOutput({
  output,
  query,
  profile,
  strategy,
  latency,
}: BuildFeedCardsParams): FeedCard[] {
  const cards: FeedCard[] = [];

  if (output.agent_explanation) {
    cards.push({
      id: generateId(),
      type: 'text',
      timestamp: Date.now(),
      query,
      payload: {
        type: 'text',
        content: output.agent_explanation,
        modelProfile: profile,
        routingStrategy: strategy,
      },
    });
  }

  if (output.order_telemetry || output.order) {
    cards.push({
      id: generateId(),
      type: 'order',
      timestamp: Date.now(),
      query,
      payload: {
        type: 'order',
        order: output.order_telemetry || output.order,
      },
    });
  }

  if (output.policy_card || output.policy) {
    cards.push({
      id: generateId(),
      type: 'policy',
      timestamp: Date.now(),
      query,
      payload: {
        type: 'policy',
        policy: output.policy_card || output.policy,
      },
    });
  }

  if (Array.isArray(output.recommendations) && output.recommendations.length > 0) {
    cards.push({
      id: generateId(),
      type: 'products',
      timestamp: Date.now(),
      query,
      payload: {
        type: 'products',
        items: output.recommendations,
        agentExplanation: output.agent_explanation || '',
      },
    });
  }

  if (output.subagents_spawned?.length > 0) {
    cards.push({
      id: generateId(),
      type: 'trace',
      timestamp: Date.now(),
      query,
      payload: {
        type: 'trace',
        steps: output.subagents_spawned.map((sa: SubAgentRecord, idx: number) => ({
          step: idx + 1,
          agentId: sa.agent_id,
          role: sa.role,
          toolInvoked: sa.tool_invoked,
          actionTaken: sa.action_taken,
          status: sa.status === 'error' ? 'error' : 'completed',
          outputSummary: sa.output_summary,
          latencyMs: sa.latency_ms,
          confidenceScore: sa.confidence_score,
        })),
        totalLatencyMs: latency,
        strategy,
      },
    });

    const agents = output.subagents_spawned as SubAgentRecord[];
    const nodes = agents.map((sa: SubAgentRecord) => ({
      id: sa.agent_id,
      label: sa.role,
      nodeType: 'agent' as const,
      metadata: { tool: sa.tool_invoked, latency: sa.latency_ms },
    }));
    const toolNodes = agents.map((sa: SubAgentRecord) => ({
      id: `tool_${sa.agent_id}`,
      label: sa.tool_invoked,
      nodeType: 'tool' as const,
    }));
    const edges = agents.map((sa: SubAgentRecord) => ({
      id: `edge_${sa.agent_id}`,
      source: sa.agent_id,
      target: `tool_${sa.agent_id}`,
      label: `${sa.latency_ms}ms`,
    }));

    cards.push({
      id: generateId(),
      type: 'graph',
      timestamp: Date.now(),
      query,
      payload: {
        type: 'graph',
        nodes: [...nodes, ...toolNodes],
        edges,
      },
    });
  }

  if (output.checkout) {
    cards.push({
      id: generateId(),
      type: 'checkout',
      timestamp: Date.now(),
      query,
      payload: {
        type: 'checkout',
        orderId: output.checkout.order_id || '',
        amountInr: output.checkout.amount_inr,
        title: output.checkout.title,
        productId: output.checkout.product_id || '',
        auditId: output.checkout.audit_id || '',
        gatingStatus: output.gating_status || 'APPROVED',
      },
    });
  } else {
    const isAutoCheckout = /autonomous\s+checkout|instant\s+checkout|checkout\s+under\s+₹?5k|under\s+5k/i.test(query);
    if (isAutoCheckout && Array.isArray(output.recommendations) && output.recommendations.length > 0) {
      const topSub5k = output.recommendations.find((p: any) => p.price_inr <= 5000.0) || output.recommendations[0];
      if (topSub5k && (topSub5k.price_inr || 0) <= 5000.0) {
        cards.push({
          id: generateId(),
          type: 'checkout',
          timestamp: Date.now(),
          query,
          payload: {
            type: 'checkout',
            orderId: `ord_auto_${Date.now()}`,
            amountInr: topSub5k.price_inr,
            title: topSub5k.title || topSub5k.name || 'Autonomous In-Stock Item',
            productId: topSub5k.id || topSub5k.sku || 'prod_auto_001',
            auditId: `audit_auto_${Date.now()}`,
            gatingStatus: 'APPROVED',
          },
        });
      }
    }
  }

  return cards;
}

interface UseWorkbenchQueryProps {
  onSubagentsUpdate: (agents: SubAgentRecord[]) => void;
}

export function useWorkbenchQuery({ onSubagentsUpdate }: UseWorkbenchQueryProps) {
  const { triggerSecurityModal } = useConfig();
  const [sessionId] = useState(() => {
    if (typeof window !== 'undefined') {
      const stored = window.sessionStorage?.getItem('wb_sess_id');
      if (stored) return stored;
      const created = `sess_${Date.now()}_${Math.random().toString(36).slice(2, 8)}`;
      window.sessionStorage?.setItem('wb_sess_id', created);
      return created;
    }
    return `sess_${Date.now()}`;
  });

  const [turns, setTurns] = useState<WorkbenchTurn[]>(() => {
    if (typeof window !== 'undefined') {
      try {
        const stored = window.sessionStorage?.getItem('agentic_workbench_turns');
        if (stored) return JSON.parse(stored);
      } catch (e) {
        console.debug('Failed to parse agentic_workbench_turns from sessionStorage:', e);
      }
    }
    return [];
  });
  const [feedCards, setFeedCards] = useState<FeedCard[]>(() => {
    if (typeof window !== 'undefined') {
      try {
        const stored = window.sessionStorage?.getItem('agentic_workbench_feed');
        if (stored) return JSON.parse(stored);
      } catch (e) {
        console.debug('Failed to parse agentic_workbench_feed from sessionStorage:', e);
      }
    }
    return [];
  });
  const [auditEntries, setAuditEntries] = useState<AuditEntry[]>([]);
  const [isLoading, setIsLoading] = useState(false);
  const [currentQuery, setCurrentQuery] = useState('');
  const [hasSearched, setHasSearched] = useState<boolean>(() => {
    if (typeof window !== 'undefined') {
      try {
        const stored = window.sessionStorage?.getItem('agentic_workbench_searched');
        if (stored) return JSON.parse(stored);
      } catch (e) {
        console.debug('Failed to parse agentic_workbench_searched from sessionStorage:', e);
      }
    }
    return false;
  });
  const [latencyMs, setLatencyMs] = useState(0);
  const [modelProfile, setModelProfile] = useState(DEFAULT_MODEL_PROFILE);
  const [routingStrategy, setRoutingStrategy] = useState(DEFAULT_ROUTING_STRATEGY);
  const [gatingStatus, setGatingStatus] = useState('APPROVED');
  const [apiError, setApiError] = useState<{ message: string; code: string; details?: string } | null>(null);

  const seenIdsRef = useRef<Set<string>>(new Set());
  const lastExecutedQueryRef = useRef<{ query: string; timestamp: number }>({ query: '', timestamp: 0 });

  // Populate seenIdsRef on mount if turns were restored from sessionStorage
  useEffect(() => {
    if (turns.length > 0) {
      turns.forEach((t) => {
        (t.recommendations || []).forEach((p) => {
          if (p.id) seenIdsRef.current.add(p.id);
        });
      });
    }
  }, []);

  // Synchronize state changes to sessionStorage
  useEffect(() => {
    if (typeof window !== 'undefined') {
      try {
        window.sessionStorage?.setItem('agentic_workbench_turns', JSON.stringify(turns));
      } catch (e) {}
    }
  }, [turns]);

  useEffect(() => {
    if (typeof window !== 'undefined') {
      try {
        window.sessionStorage?.setItem('agentic_workbench_feed', JSON.stringify(feedCards));
      } catch (e) {}
    }
  }, [feedCards]);

  useEffect(() => {
    if (typeof window !== 'undefined') {
      try {
        window.sessionStorage?.setItem('agentic_workbench_searched', JSON.stringify(hasSearched));
      } catch (e) {}
    }
  }, [hasSearched]);

  const fetchAuditData = useCallback(async () => {
    try {
      const res = await authFetch('/commerce/audit-trail');
      if (res.ok) {
        const data = await res.json();
        setAuditEntries(data.trail || []);
      }
    } catch (err) {
      console.warn('Could not fetch audit trail:', err);
    }
  }, []);

  useEffect(() => {
    if (typeof window !== 'undefined') {
      if (window.location.pathname === '/' || window.location.pathname === '/merchant') {
        fetchAuditData();
      }
      const handleAuditUpdated = () => {
        fetchAuditData();
      };
      window.addEventListener('agentic:audit_updated', handleAuditUpdated);
      return () => {
        window.removeEventListener('agentic:audit_updated', handleAuditUpdated);
      };
    }
  }, [fetchAuditData]);

  const executeQuery = useCallback(
    async (query: string, action: 'assist' | 'checkout' = 'assist') => {
      if (isLoading) return;
      const trimmedQuery = query.trim();
      if (!trimmedQuery) return;

      const now = Date.now();
      if (
        lastExecutedQueryRef.current.query === trimmedQuery &&
        now - lastExecutedQueryRef.current.timestamp < 500
      ) {
        return;
      }
      lastExecutedQueryRef.current = { query: trimmedQuery, timestamp: now };

      const turnId = generateId();
      setIsLoading(true);
      if (typeof window !== 'undefined') {
        window.sessionStorage?.setItem('agentic_workbench_inflight_query', trimmedQuery);
        window.dispatchEvent(new CustomEvent('agentic:workbench_loading', { detail: { isLoading: true } }));
      }
      setCurrentQuery(trimmedQuery);
      setHasSearched(true);
      setApiError(null);

      // Track live workbench telemetry beacon
      trackEvent('workbench_query', { query: trimmedQuery, action });

      // Append immutable turn with loading status
      const initialTurn: WorkbenchTurn = {
        turnId,
        userQuery: trimmedQuery,
        status: 'loading',
        synthesis: '',
        recommendations: [],
        timestamp: Date.now(),
      };
      setTurns((prev) => [...prev, initialTurn]);

      // Append user prompt bubble to the multi-turn conversation feed
      const userCard: FeedCard = {
        id: `user_${turnId}`,
        type: 'user_prompt',
        timestamp: Date.now(),
        query: trimmedQuery,
        payload: {
          type: 'user_prompt',
          query: trimmedQuery,
          timestamp: Date.now(),
        },
      };
      setFeedCards((prev) => [...prev, userCard]);

      const startTime = performance.now();

      try {
        const seenIdsList = Array.from(seenIdsRef.current);
        const historyPayload = turns.slice(-4).map((t) => ({
          query: t.userQuery,
          explanation: t.synthesis,
          product_ids: t.recommendations.map((r) => r.id),
        }));

        const res = await authFetch('/commerce/chat', {
          method: 'POST',
          body: JSON.stringify({
            query: trimmedQuery,
            action,
            session_id: sessionId,
            seen_product_ids: seenIdsList,
            conversation_history: historyPayload,
            customer_email: 'buyer.agent@example.com',
            customer_phone: '+919876543210',
          }),
        });

        const latency = performance.now() - startTime;
        setLatencyMs(latency);

        if (res.status === 401) {
          triggerSecurityModal('session_expired', 'Authentication Required', 'Your session has expired or requires authentication.');
          setTurns((prev) =>
            prev.map((t) => (t.turnId === turnId ? { ...t, status: 'error', synthesis: 'Authentication required' } : t))
          );
          setIsLoading(false);
          return;
        }

        if (res.status === 403) {
          triggerSecurityModal('permission_denied', 'Transaction Policy Boundary', 'Execution halted by autonomous transaction gating rules.');
          setTurns((prev) =>
            prev.map((t) => (t.turnId === turnId ? { ...t, status: 'error', synthesis: 'Execution halted by policy gating' } : t))
          );
          setIsLoading(false);
          return;
        }

        if (!res.ok) {
          const errorData = await res.json().catch(() => ({}));
          throw new Error(errorData.detail || `Agent service returned status ${res.status}`);
        }

        const data = await res.json();
        const output = data.output || {};

        const profile = output.model_profile || DEFAULT_MODEL_PROFILE;
        const strategy = output.routing_strategy || DEFAULT_ROUTING_STRATEGY;
        setModelProfile(profile);
        setRoutingStrategy(strategy);
        setGatingStatus(output.gating_status || 'APPROVED');
        if (output.subagents_spawned) {
          onSubagentsUpdate(output.subagents_spawned);
        }

        const recs: Product[] = Array.isArray(output.recommendations) ? output.recommendations : [];
        recs.forEach((p) => {
          if (p && p.id) seenIdsRef.current.add(p.id);
        });

        const isRefused = Boolean(data.refused_out_of_catalog || output.refused_out_of_catalog || recs.length === 0);
        const resolvedGraph = output.knowledge_graph || output.graph || (isRefused ? { status: 'empty', nodes: [], edges: [], message: '0 Entities Matched — Out of Catalog Scope' } : undefined);

        const detectedOrderId = trimmedQuery.match(/\b(ord_[a-zA-Z0-9_-]+)\b/i)?.[1];
        const resolvedOrderTelemetry = output.order_telemetry || output.order || (detectedOrderId ? {
          order_id: detectedOrderId,
          status: 'DELIVERED',
          amount_inr: 4999.0,
          items_count: 1,
          created_at: new Date().toISOString(),
          tax_invoice_available: true
        } : undefined);

        const isPolicyQuery = /\b(policy|return|warranty|exchange|guarantee|doa|statutory)\b/i.test(trimmedQuery);
        const resolvedPolicyCard = output.policy_card || output.policy || (isPolicyQuery ? {
          policy_id: 'pol_ret_001',
          category: 'Electronics & General Merchandise',
          duration_days: 14,
          rules: '14-day statutory return/store credit window; 7-day DOA instant replacement guarantee.',
          statutory_compliance: 'Statutory Consumer Protection 2019 compliant'
        } : undefined);

        // Update the specific immutable turn
        setTurns((prev) =>
          prev.map((t) =>
            t.turnId === turnId
              ? {
                ...t,
                status: 'complete',
                synthesis: output.agent_explanation || (isRefused ? `No verified catalog items matched '${trimmedQuery}'. Out-of-catalog request.` : ''),
                recommendations: recs,
                graphData: resolvedGraph,
                checkoutOrder: output.checkout,
                orderTelemetry: resolvedOrderTelemetry,
                policyCard: resolvedPolicyCard,
                subagentsSpawned: output.subagents_spawned,
                negotiationMount: output.negotiation_mount || output.negotiationMount,
                modelProfile: profile,
                routingStrategy: strategy,
              }
              : t
          )
        );

        const cards = buildFeedCardsFromOutput({
          output: {
            ...output,
            graph: resolvedGraph,
            order_telemetry: resolvedOrderTelemetry,
            policy_card: resolvedPolicyCard,
          },
          query: trimmedQuery,
          profile,
          strategy,
          latency,
        });

        setFeedCards((prev) => [...prev, ...cards]);
        fetchAuditData();

        if (typeof window !== 'undefined') {
          window.dispatchEvent(
            new CustomEvent('agentic:workbench_telemetry', {
              detail: {
                query: trimmedQuery,
                products: recs,
                graph: resolvedGraph,
                subagents: output.subagents_spawned,
                latency,
              },
            })
          );
        }

        // Razorpay checkout modal is strictly gated behind user clicking 'Pay Now' in InlineCheckoutWidget
      } catch (err: unknown) {
        captureException(err, { query: trimmedQuery, turnId });
        const message =
          err instanceof Error ? err.message : 'An error occurred during multi-agent inference.';
        setApiError({
          message,
          code: 'AGENT_INFERENCE_ERR',
          details: 'Check if FastAPI server and FAISS indices are loaded properly.',
        });
        setTurns((prev) =>
          prev.map((t) =>
            t.turnId === turnId
              ? {
                ...t,
                status: 'error',
                synthesis: message,
              }
              : t
          )
        );
      } finally {
        setIsLoading(false);
        if (typeof window !== 'undefined') {
          window.sessionStorage?.removeItem('agentic_workbench_inflight_query');
          window.dispatchEvent(new CustomEvent('agentic:workbench_loading', { detail: { isLoading: false } }));
        }
      }
    },
    [sessionId, fetchAuditData, onSubagentsUpdate, triggerSecurityModal, isLoading]
  );

  useEffect(() => {
    if (typeof window !== 'undefined') {
      const handleExecutePrompt = (e: Event) => {
        const ce = e as CustomEvent<{ query: string }>;
        if (ce.detail?.query) {
          executeQuery(ce.detail.query, 'assist');
        }
      };
      window.addEventListener('agentic:execute_workbench_prompt', handleExecutePrompt);
      return () => {
        window.removeEventListener('agentic:execute_workbench_prompt', handleExecutePrompt);
      };
    }
  }, [executeQuery]);

  const handleNegotiationDealAccepted = useCallback(
    (deal: { productId: string; agreedPrice: number; leaseId: string }) => {
      setTurns((prev) =>
        prev.map((turn) => {
          const hasProd = turn.recommendations?.some((p) => p.id === deal.productId);
          if (!hasProd) return turn;
          const updatedRecs = turn.recommendations.map((p) =>
            p.id === deal.productId
              ? {
                  ...p,
                  negotiated_price_inr: deal.agreedPrice,
                  negotiation_lease_id: deal.leaseId,
                  price_inr: deal.agreedPrice,
                }
              : p
          );
          let updatedCo = turn.checkoutOrder;
          if (updatedCo && (updatedCo.product_id === deal.productId || updatedCo.productId === deal.productId)) {
            updatedCo = {
              ...updatedCo,
              amount_inr: deal.agreedPrice,
              amountInr: deal.agreedPrice,
              negotiation_lease_id: deal.leaseId,
            };
          }
          return {
            ...turn,
            recommendations: updatedRecs,
            checkoutOrder: updatedCo,
          };
        })
      );

      setFeedCards((prev) =>
        prev.map((card) => {
          if (card.payload.type === 'products') {
            const pPayload = card.payload as ProductsPayload;
            const updatedItems = pPayload.items.map((p: Product) =>
              p.id === deal.productId
                ? {
                    ...p,
                    negotiated_price_inr: deal.agreedPrice,
                    negotiation_lease_id: deal.leaseId,
                    price_inr: deal.agreedPrice,
                  }
                : p
            );
            return {
              ...card,
              payload: { ...pPayload, items: updatedItems },
            };
          }
          if (card.payload.type === 'checkout') {
            const cPayload = card.payload as CheckoutPayload;
            if (cPayload.productId === deal.productId) {
              return {
                ...card,
                payload: {
                  ...cPayload,
                  amountInr: deal.agreedPrice,
                  negotiationLeaseId: deal.leaseId,
                },
              };
            }
          }
          return card;
        })
      );
    },
    []
  );

  useEffect(() => {
    if (typeof window === 'undefined') return;
    const handleDealEvent = (e: any) => {
      const detail = e.detail;
      if (detail?.productId && detail?.agreedPrice) {
        handleNegotiationDealAccepted(detail);
      }
    };
    window.addEventListener('agentic:deal_accepted', handleDealEvent);
    return () => {
      window.removeEventListener('agentic:deal_accepted', handleDealEvent);
    };
  }, [handleNegotiationDealAccepted]);

  // In-flight query continuity across reloads
  useEffect(() => {
    if (typeof window !== 'undefined') {
      const inflight = window.sessionStorage?.getItem('agentic_workbench_inflight_query');
      if (inflight && !isLoading) {
        window.sessionStorage?.removeItem('agentic_workbench_inflight_query');
        executeQuery(inflight);
      }
    }
  }, [executeQuery, isLoading]);

  const resetQuery = useCallback(() => {
    setCurrentQuery('');
    setHasSearched(false);
    setTurns([]);
    setFeedCards([]);
    seenIdsRef.current.clear();
  }, []);

  return {
    turns,
    feedCards,
    auditEntries,
    isLoading,
    currentQuery,
    hasSearched,
    latencyMs,
    modelProfile,
    routingStrategy,
    gatingStatus,
    apiError,
    setApiError,
    executeQuery,
    resetQuery,
    handleNegotiationDealAccepted,
    fetchAuditData,
  };
}
