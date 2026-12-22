/** Agentic Commerce Agentic Commerce — Workbench Type Definitions */

import type { AuditEntry } from '@/components/AuditTrail';

/* ─── Feed Card System ─── */

export type FeedCardType =
  | 'user_prompt'
  | 'text'
  | 'products'
  | 'checkout'
  | 'trace'
  | 'graph'
  | 'error'
  | 'order'
  | 'policy'
  | 'decision'
  | 'resolution';

export interface FeedCard {
  id: string;
  type: FeedCardType;
  timestamp: number;
  query: string;
  payload: FeedCardPayload;
}

export type FeedCardPayload =
  | UserPromptPayload
  | TextPayload
  | ProductsPayload
  | CheckoutPayload
  | TracePayload
  | GraphPayload
  | ErrorPayload
  | OrderPayload
  | PolicyPayload
  | DecisionPayload;

export interface DecisionPayload {
  type: 'decision' | 'resolution';
  decision?: string;
  payout_inr?: number;
  confidence?: number;
  reason?: string;
  policy_citation?: string;
  evaluation?: any;
  [key: string]: any;
}

export interface OrderTelemetry {
  order_id: string;
  status: string;
  amount_inr: number;
  items_count?: number;
  created_at?: string;
  tax_invoice_available?: boolean;
}

export interface OrderPayload {
  type: 'order';
  order: OrderTelemetry;
}

export interface PolicyCardData {
  policy_id: string;
  category: string;
  duration_days: number;
  rules: string;
  statutory_compliance?: string;
}

export interface PolicyPayload {
  type: 'policy';
  policy: PolicyCardData;
}

export interface UserPromptPayload {
  type: 'user_prompt';
  query: string;
  timestamp?: number;
}

export interface TextPayload {
  type: 'text';
  content: string;
  modelProfile: string;
  routingStrategy: string;
}

export interface ProductsPayload {
  type: 'products';
  items: Product[];
  agentExplanation: string;
}

export interface CheckoutPayload {
  type: 'checkout';
  orderId: string;
  amountInr: number;
  title: string;
  productId: string;
  auditId: string;
  gatingStatus: 'APPROVED' | 'BLOCKED' | 'PENDING';
  negotiationLeaseId?: string;
  negotiation_lease_id?: string;
}

export interface TracePayload {
  type: 'trace';
  steps: TraceStep[];
  totalLatencyMs: number;
  strategy: string;
}

export interface GraphPayload {
  type: 'graph';
  nodes: GraphNode[];
  edges: GraphEdge[];
}

export interface ErrorPayload {
  type: 'error';
  message: string;
  code: string;
  details?: string;
}

/* ─── Product (matches existing backend contract) ─── */

export interface Product {
  id: string;
  title: string;
  price_inr: number;
  category?: string;
  description?: string;
  in_stock?: boolean;
  sku?: string;
  brand?: string;
  image_url?: string;
  url?: string;
  relevance_score?: number;
  similarity_score?: number;
  match_percentage?: number;
  match_pct?: number;
  reranker_score?: number;
  rrf_score?: number;
  negotiated_price_inr?: number;
  negotiation_lease_id?: string;
  /** Suggested to go with the searched item rather than matched to the query. */
  is_cross_sell?: boolean;
}

export interface CartItem extends Product {
  quantity: number;
  originalPrice?: number;
  negotiatedPrice?: number;
  dealToken?: string;
  negotiationLeaseId?: string;
  negotiation_lease_id?: string;
  isNegotiated?: boolean;
}

/* ─── Execution Trace ─── */

export interface TraceStep {
  step: number;
  agentId: string;
  role: string;
  toolInvoked: string;
  actionTaken: string;
  status: 'completed' | 'error' | 'running';
  outputSummary: string;
  latencyMs: number;
  confidenceScore?: number;
}

/* ─── Knowledge Graph ─── */

export type GraphNodeType = 'agent' | 'tool' | 'data';

export interface GraphNode {
  id: string;
  label: string;
  nodeType?: GraphNodeType | string;
  type?: string;
  metadata?: Record<string, string | number>;
}

export interface GraphEdge {
  id: string;
  source: string;
  target: string;
  label?: string;
}


/* ─── Hardware Telemetry ─── */

export interface TelemetrySnapshot {
  activeModel: string;
  vectorIndexCount?: number;
  vectorQueryLatencyMs?: number;
  gatingDailyUsedInr: number;
  gatingDailyCapInr: number;
  uptime: number;
  promptTokens?: number;
  completionTokens?: number;
  totalTokens?: number;
  costUsd?: number;
  costInr?: number;
  cacheHitRatio?: number;
}

/* ─── Workbench State ─── */

export interface WorkbenchState {
  feedCards: FeedCard[];
  cartItems: CartItem[];
  auditEntries: AuditEntry[];
  telemetry: TelemetrySnapshot | null;
  isLoading: boolean;
  isCartOpen: boolean;
  currentQuery: string;
  hasSearched: boolean;
  latencyMs: number;
  modelProfile: string;
  routingStrategy: string;
  gatingStatus: string;
}

export interface WorkbenchActions {
  executeQuery: (query: string, action?: 'assist' | 'checkout') => Promise<void>;
  addToCart: (product: Product) => void;
  updateCartQuantity: (productId: string, delta: number) => void;
  removeCartItem: (productId: string) => void;
  initiateCheckout: (product: Product) => Promise<void>;
  cartCheckout: () => Promise<void>;
  resetQuery: () => void;
  cancelQuery: () => void;
  toggleCart: (open?: boolean) => void;
}


/* ─── SubAgent (backward-compatible with existing backend shape) ─── */

export interface SubAgentRecord {
  agent_id: string;
  role: string;
  tool_invoked: string;
  action_taken: string;
  status: string;
  output_summary: string;
  latency_ms: number;
  confidence_score?: number;
}

