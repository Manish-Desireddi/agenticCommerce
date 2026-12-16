'use client';

import React, { useState, useEffect, useMemo, useRef } from 'react';
import {
  ReactFlow,
  Controls,
  Background,
  MarkerType,
  Handle,
  Position,
  ReactFlowProvider,
  useReactFlow,
  type Node,
  type Edge,
} from '@xyflow/react';
import '@xyflow/react/dist/style.css';
import type { GraphNode, GraphEdge, Product } from '@/types/workbench.types';
import { Share2, Network, ExternalLink } from 'lucide-react';
import { formatINR } from '@/utils/formatters';

export interface KnowledgeGraphCardProps {
  nodes?: GraphNode[];
  edges?: GraphEdge[];
  feedCards?: any[];
  hasSearched?: boolean;
  turns?: any[];
  activeTurnId?: string;
  onSelectProduct?: (productId: string) => void;
}

// Backend graph labels use schema vocabulary; translate them for shoppers at the render boundary.
const EDGE_LABELS: Record<string, string> = {
  TAXED_UNDER: 'Taxed as',
  GOVERNED_BY: 'Covered by',
  PRODUCED_BY: 'Made by',
  CLASSIFIED_AS: 'Category',
  SUPPLIED_BY: 'Supplied by',
  STOCKED_AT: 'Stocked at',
  RELATES_TO: 'Related to',
  'GST Slab': 'GST rate',
};

function plainEdgeLabel(label?: string): string | undefined {
  if (!label) return label;
  const match = label.match(/^MATCH\s*\(([\d.]+)%\)$/i);
  if (match) return `${Math.round(Number(match[1]))}% match`;
  return EDGE_LABELS[label] ?? label;
}

function plainNodeLabel(label: string): string {
  return label
    .replace(/HSN\s*\d+\s*[•(]\s*(\d+%\s*GST)\)?/i, '$1')
    .replace(/\bStatutory\s+/gi, '')
    .replace(/\s*\(Edition\s+\d+\)/gi, '');
}

const getNodeBadgeClasses = (type: string) => {
  const t = (type || '').toUpperCase();
  if (t === 'PRODUCT') {
    return 'bg-[#1E1E1E] text-[#0052FF] border border-[#0052FF]';
  }
  if (t === 'POLICY' || t === 'COMPLIANCE') {
    return 'bg-[#1E1E1E] text-[#34D399] border border-[#059669]';
  }
  if (t === 'QUERY' || t === 'INTENT') {
    return 'bg-[#1E1E1E] text-[#FBBF24] border border-[#D97706]';
  }
  return 'bg-[#1E1E1E] text-[#A1A1AA] border border-[#27272A]';
};

function FlowFitViewHandler({
  containerRef,
  activeCount,
  turnId,
}: {
  containerRef: React.RefObject<HTMLDivElement | null>;
  activeCount: number;
  turnId?: string;
}) {
  const { fitView } = useReactFlow();

  useEffect(() => {
    const timer = setTimeout(() => {
      fitView({ padding: 0.22, duration: 300 });
    }, 80);
    return () => clearTimeout(timer);
  }, [activeCount, turnId, fitView]);

  useEffect(() => {
    const el = containerRef.current;
    if (!el) return;

    const observer = new ResizeObserver(() => {
      fitView({ padding: 0.22, duration: 300 });
    });
    observer.observe(el);

    return () => {
      observer.disconnect();
    };
  }, [containerRef, fitView]);

  return null;
}

const CustomNode = ({ data }: { data: any }) => {
  return (
    <div
      onClick={data.onClick}
      className="bg-[#141414] rounded-[6px] border border-[#27272A] hover:border-[#0052FF] p-3 min-w-[170px] max-w-[240px] transition-all cursor-pointer group"
    >
      <Handle type="target" position={Position.Left} className="!bg-[#536684] !w-2 !h-2" />
      <div className="flex flex-col space-y-1.5">
        <div className="flex items-center justify-between gap-1.5">
          <span
            className={`px-2 py-0.5 rounded-[4px] text-[10px] font-mono font-bold uppercase tracking-wider shrink-0 ${getNodeBadgeClasses(
              data.type
            )}`}
          >
            {data.type}
          </span>
          {data.productId && (
            <ExternalLink className="w-3 h-3 text-[#71717A] group-hover:text-[#0052FF] transition-colors" />
          )}
        </div>
        <span className="text-xs font-sans font-medium text-[#A1A1AA] line-clamp-2">
          {data.label}
        </span>
      </div>
      <Handle type="source" position={Position.Right} className="!bg-[#536684] !w-2 !h-2" />
    </div>
  );
};

const nodeTypes = {
  custom: CustomNode,
};

function isTraceNode(n: any): boolean {
  const id = String(n.id || '').toLowerCase();
  const label = String(n.label || '').toLowerCase();
  const type = String(n.nodeType || n.type || '').toLowerCase();
  return (
    id.startsWith('tool_') ||
    id.startsWith('sub_') ||
    id.startsWith('agent_') ||
    label.includes('router') ||
    label.includes('retrieval') ||
    label.includes('chroma_hybrid') ||
    type === 'agent' ||
    type === 'tool'
  );
}

function buildCommerceEntityDAG(
  query: string,
  recs: Product[]
): { nodes: GraphNode[]; edges: GraphEdge[] } {
  if (!recs || recs.length === 0) {
    return { nodes: [], edges: [] };
  }

  // Deduplicate products by normalized base title
  const seenBaseTitles = new Set<string>();
  const uniqueRecs: Product[] = [];
  for (const item of recs) {
    const rawTitle = item.title || (item as any).name || '';
    const normTitle = rawTitle.split(' - ')[0].split(' (')[0].trim().toLowerCase();
    if (!seenBaseTitles.has(normTitle)) {
      seenBaseTitles.add(normTitle);
      uniqueRecs.push(item);
    }
    if (uniqueRecs.length >= 4) break;
  }

  const nodes: GraphNode[] = [];
  const edges: GraphEdge[] = [];

  // Tier 0: Root Intent / Query
  const trimmedQuery = query || 'Active Catalog Search';
  const queryDisplay =
    trimmedQuery.length > 30 ? `${trimmedQuery.slice(0, 30)}...` : trimmedQuery;
  const intentNodeId = 'node_query';
  nodes.push({
    id: intentNodeId,
    label: `Query: "${queryDisplay}"`,
    nodeType: 'QUERY',
  });

  const topItems = uniqueRecs;

  topItems.forEach((product, idx) => {
    const prodNodeId = `node_prod_${product.id}`;
    const pTitle =
      product.title.length > 28 ? `${product.title.slice(0, 28)}...` : product.title;
    const formattedPrice = formatINR(product.price_inr || 0);

    // Tier 1: Matched Catalog SKU
    nodes.push({
      id: prodNodeId,
      label: `${pTitle} (₹${formattedPrice})`,
      nodeType: 'PRODUCT',
      productId: product.id,
      metadata: { sku: product.sku || product.id, price: product.price_inr },
    } as any);

    const pAny = product as any;
    const pct = typeof pAny.match_pct === 'number'
      ? Math.round(pAny.match_pct)
      : typeof pAny.match_percentage === 'number'
      ? Math.round(pAny.match_percentage)
      : typeof product.similarity_score === 'number'
      ? Math.round(product.similarity_score * 100)
      : typeof product.relevance_score === 'number'
      ? Math.round(product.relevance_score * 100)
      : typeof pAny.reranker_score === 'number'
      ? Math.round(pAny.reranker_score * 100)
      : typeof pAny.rrf_score === 'number'
      ? Math.round(pAny.rrf_score * 100)
      : null;

    const matchLabel = pct !== null ? `${pct}% Match` : 'Rank Match';

    edges.push({
      id: `edge_query_${prodNodeId}`,
      source: intentNodeId,
      target: prodNodeId,
      label: matchLabel,
    });

    // Resolve Category Context for Tier 2 Compliance & Tier 3 Bundles
    const cat = (product.category || '').toLowerCase();
    const titleLower = product.title.toLowerCase();
    const isDairy =
      cat.includes('dairy') ||
      cat.includes('milk') ||
      titleLower.includes('milk') ||
      titleLower.includes('ghee') ||
      titleLower.includes('curd');
    const isApparel =
      cat.includes('apparel') ||
      cat.includes('fashion') ||
      titleLower.includes('denim') ||
      titleLower.includes('jeans') ||
      titleLower.includes('shirt');
    const isElectronics =
      cat.includes('electronic') ||
      cat.includes('audio') ||
      titleLower.includes('earbuds') ||
      titleLower.includes('monitor') ||
      titleLower.includes('charger');

    let hsnLabel = '18% GST';
    let policyLabel = '7-day replacement • 14-day return';
    let bundleLabel = 'Fast-Charging Cable (₹299)';

    if (isDairy) {
      hsnLabel = '5% GST';
      policyLabel = '24h Freshness Guarantee';
      bundleLabel = 'Amul Artisanal Butter (₹275)';
    } else if (isApparel) {
      hsnLabel = '12% GST';
      policyLabel = '14-day exchange or return';
      bundleLabel = 'Wrogn Leather Belt Bundle (₹899)';
    } else if (isElectronics) {
      hsnLabel = '18% GST';
      policyLabel = '7d DOA Instant Replacement';
      bundleLabel = 'Braided Type-C Cable Bundle (₹399)';
    }

    // Tier 2: Compliance (Tax HSN & Statutory Policy)
    const taxNodeId = `node_tax_${product.id}`;
    nodes.push({
      id: taxNodeId,
      label: hsnLabel,
      nodeType: 'TAX',
    });
    edges.push({
      id: `edge_tax_${prodNodeId}`,
      source: prodNodeId,
      target: taxNodeId,
      label: 'GST Slab',
    });

    const polNodeId = `node_pol_${product.id}`;
    nodes.push({
      id: polNodeId,
      label: policyLabel,
      nodeType: 'POLICY',
    });
    edges.push({
      id: `edge_pol_${prodNodeId}`,
      source: prodNodeId,
      target: polNodeId,
      label: 'Policy',
    });

    // Tier 3: Complementary Bundle / Upgrade SKU
    const bundleNodeId = `node_bundle_${product.id}`;
    nodes.push({
      id: bundleNodeId,
      label: bundleLabel,
      nodeType: 'BUNDLE',
    });
    edges.push({
      id: `edge_bundle_${prodNodeId}`,
      source: prodNodeId,
      target: bundleNodeId,
      label: 'Bundle Deal',
    });
  });

  return { nodes, edges };
}

export function KnowledgeGraphCard({
  nodes = [],
  edges = [],
  feedCards = [],
  hasSearched = false,
  turns = [],
  activeTurnId,
  onSelectProduct,
}: KnowledgeGraphCardProps) {
  const [userSelectedTurnId, setUserSelectedTurnId] = useState<string | undefined>(undefined);
  const [storedTurns, setStoredTurns] = useState<any[]>([]);

  // 1. Hydrate from sessionStorage if turns prop is empty
  useEffect(() => {
    if (typeof window !== 'undefined' && (!turns || turns.length === 0)) {
      try {
        const raw = sessionStorage.getItem('agentic_workbench_turns');
        if (raw) {
          const parsed = JSON.parse(raw);
          if (Array.isArray(parsed) && parsed.length > 0) {
            setStoredTurns(parsed);
          }
        }
      } catch (e) {
        // silent
      }
    }
  }, [turns]);

  const allTurns = useMemo(() => {
    return turns && turns.length > 0 ? turns : storedTurns;
  }, [turns, storedTurns]);

  const lastTurnKey =
    allTurns.length > 0
      ? allTurns[allTurns.length - 1].turnId ||
        allTurns[allTurns.length - 1].id ||
        String(allTurns.length)
      : '';

  // 2. Auto-select latest turn whenever allTurns changes (e.g. Prompt #2 executes)
  useEffect(() => {
    if (allTurns.length > 0) {
      const latestTurn = allTurns[allTurns.length - 1];
      setUserSelectedTurnId(latestTurn.turnId || latestTurn.id);
    }
  }, [allTurns.length, lastTurnKey]);

  const effectiveTurnId =
    userSelectedTurnId ||
    activeTurnId ||
    (allTurns.length > 0
      ? allTurns[allTurns.length - 1].turnId || allTurns[allTurns.length - 1].id
      : undefined);

  const activeTurn = useMemo(() => {
    if (!allTurns || allTurns.length === 0) return null;
    return (
      allTurns.find((t) => t.turnId === effectiveTurnId || t.id === effectiveTurnId) ||
      allTurns[allTurns.length - 1]
    );
  }, [allTurns, effectiveTurnId]);

  const { activeNodes, activeEdges, isEmpty, isIdle } = useMemo(() => {
    // 1. Inspect active turn
    if (activeTurn) {
      const turnRecs = activeTurn.recommendations || [];
      const turnQuery = activeTurn.userQuery || '';

      if (activeTurn.status === 'complete' && turnRecs.length === 0) {
        return { activeNodes: [] as GraphNode[], activeEdges: [] as GraphEdge[], isEmpty: true, isIdle: false };
      }

      if (turnRecs.length > 0) {
        const rawNodes: GraphNode[] = activeTurn.graphData?.nodes || [];
        const cleanNodes = rawNodes.filter((n) => !isTraceNode(n));

        if (cleanNodes.length >= 3) {
          // Deduplicate by base title for PRODUCT / BUNDLE nodes
          const seenNorm = new Set<string>();
          const dedupedCleanNodes: GraphNode[] = [];
          for (const n of cleanNodes) {
            const nType = String(n.nodeType || (n as any).type || '').toUpperCase();
            if (nType === 'PRODUCT' || nType === 'BUNDLE') {
              const baseTitle = String(n.label || (n as any).title || '')
                .split(' - ')[0]
                .split(' (')[0]
                .trim()
                .toLowerCase();
              if (seenNorm.has(baseTitle)) continue;
              seenNorm.add(baseTitle);
            }
            dedupedCleanNodes.push(n);
          }

          const cleanEdges = (activeTurn.graphData?.edges || []).filter((e: any) =>
            dedupedCleanNodes.some((cn) => cn.id === e.source) &&
            dedupedCleanNodes.some((cn) => cn.id === e.target)
          );
          return { activeNodes: dedupedCleanNodes, activeEdges: cleanEdges, isEmpty: false, isIdle: false };
        }

        const built = buildCommerceEntityDAG(turnQuery, turnRecs);
        return { activeNodes: built.nodes, activeEdges: built.edges, isEmpty: false, isIdle: false };
      }
    }

    // 2. Inspect feedCards if turns are not yet populated
    if (feedCards && feedCards.length > 0) {
      const prodCard = feedCards.find(
        (c) => c.type === 'products' && Array.isArray(c.payload?.items) && c.payload.items.length > 0
      );
      if (prodCard) {
        const queryCard = feedCards.find((c) => c.type === 'user_prompt');
        const query = queryCard?.payload?.query || prodCard.query || 'Catalog Search';
        const built = buildCommerceEntityDAG(query, prodCard.payload.items);
        return { activeNodes: built.nodes, activeEdges: built.edges, isEmpty: false, isIdle: false };
      }
    }

    // 3. Inspect explicit nodes prop after purging trace nodes
    if (nodes && nodes.length > 0) {
      const cleanNodes = nodes.filter((n) => !isTraceNode(n));
      if (cleanNodes.length > 0) {
        const seenNorm = new Set<string>();
        const dedupedCleanNodes: GraphNode[] = [];
        for (const n of cleanNodes) {
          const nType = String(n.nodeType || (n as any).type || '').toUpperCase();
          if (nType === 'PRODUCT' || nType === 'BUNDLE') {
            const baseTitle = String(n.label || (n as any).title || '')
              .split(' - ')[0]
              .split(' (')[0]
              .trim()
              .toLowerCase();
            if (seenNorm.has(baseTitle)) continue;
            seenNorm.add(baseTitle);
          }
          dedupedCleanNodes.push(n);
        }
        const cleanEdges = (edges || []).filter((e) =>
          dedupedCleanNodes.some((cn) => cn.id === e.source) &&
          dedupedCleanNodes.some((cn) => cn.id === e.target)
        );
        return { activeNodes: dedupedCleanNodes, activeEdges: cleanEdges, isEmpty: false, isIdle: false };
      }
    }

    // 4. Default idle or empty states
    if (hasSearched || allTurns.length > 0) {
      return { activeNodes: [] as GraphNode[], activeEdges: [] as GraphEdge[], isEmpty: true, isIdle: false };
    }

    return { activeNodes: [] as GraphNode[], activeEdges: [] as GraphEdge[], isEmpty: true, isIdle: true };
  }, [activeTurn, feedCards, nodes, edges, hasSearched, allTurns.length]);
  const containerRef = useRef<HTMLDivElement>(null);

  const handleNodeClick = (_: React.MouseEvent, node: Node) => {
    const nodeData = node.data as any;
    if (nodeData.productId) {
      if (onSelectProduct) {
        onSelectProduct(nodeData.productId);
      } else if (typeof window !== 'undefined') {
        window.location.href = `/product/${nodeData.productId}`;
      }
    }
  };

  // 4-Column Collision-Free DAG Layout:
  // Col 0 (x = 0): INTENT / QUERY node
  // Col 1 (x = 360): PRODUCT nodes
  // Col 2 (x = 740): TAX_HSN and POLICY nodes
  // Col 3 (x = 1120): BUNDLE / UPGRADE nodes
  const reactFlowNodes: Node[] = useMemo(() => {
    let prodIdx = 0;
    let taxPolIdx = 0;
    let bundleIdx = 0;

    return activeNodes.map((node, index) => {
      let x = 0;
      let y = 140;
      const nType = String(node.nodeType || (node as any).type || '').toUpperCase();

      if (nType === 'INTENT' || nType === 'QUERY' || node.id === 'node_query' || node.id === 'node_intent') {
        x = 0;
        y = 140;
      } else if (nType === 'PRODUCT' || node.id.startsWith('node_prod')) {
        x = 360;
        y = prodIdx * 140;
        prodIdx++;
      } else if (
        nType === 'TAX' ||
        nType === 'POLICY' ||
        nType === 'COMPLIANCE' ||
        nType === 'BRAND' ||
        nType === 'CATEGORY' ||
        node.id.startsWith('node_tax') ||
        node.id.startsWith('node_pol') ||
        node.id.startsWith('node_brand') ||
        node.id.startsWith('node_cat')
      ) {
        x = 740;
        y = taxPolIdx * 130;
        taxPolIdx++;
      } else if (
        nType === 'BUNDLE' ||
        nType === 'UPGRADE' ||
        node.id.startsWith('node_bundle') ||
        node.id.startsWith('node_up')
      ) {
        x = 1120;
        y = bundleIdx * 140;
        bundleIdx++;
      } else {
        x = 360 + (index % 3) * 360;
        y = index * 120;
      }

      const pId = (node as any).productId || (node as any).metadata?.sku || undefined;

      return {
        id: node.id,
        type: 'custom',
        position: { x, y },
        data: {
          label: plainNodeLabel(String(node.label ?? '')),
          type: nType || 'ENTITY',
          productId: pId,
        },
      };
    });
  }, [activeNodes]);

  const reactFlowEdges: Edge[] = useMemo(() => {
    return activeEdges.map((edge: GraphEdge) => ({
      id: edge.id,
      source: edge.source,
      target: edge.target,
      label: plainEdgeLabel(edge.label),
      animated: true,
      style: { stroke: '#0052FF', strokeWidth: 1.5 },
      labelBgStyle: { fill: '#1E1E1E', stroke: '#27272A', strokeWidth: 1 },
      labelStyle: { fill: '#A1A1AA', fontSize: 10, fontWeight: 600 },
      labelBgPadding: [6, 3] as [number, number],
      labelBgBorderRadius: 4,
      markerEnd: {
        type: MarkerType.ArrowClosed,
        color: '#0052FF',
      },
    }));
  }, [activeEdges]);

  return (
    <div
      ref={containerRef}
      className="bg-[#141414] rounded-[8px] border border-[#27272A] overflow-hidden flex flex-col h-[520px]"
    >
      <div className="px-4 py-3 border-b border-[#27272A] bg-[#0A0A0A] flex items-center justify-between gap-3">
        <div className="flex items-center space-x-2">
          <Network className="w-4 h-4 text-blade-primary-accent" />
          <h3 className="text-xs font-bold uppercase tracking-wider font-mono text-[#A1A1AA]">
            How we found these
          </h3>
        </div>

        {allTurns.length > 1 && (
          <div className="flex items-center gap-1.5 overflow-x-auto">
            {allTurns.map((t, idx) => {
              const tId = t.turnId || t.id || `turn-${idx}`;
              const isSelected = effectiveTurnId === tId || (!effectiveTurnId && idx === allTurns.length - 1);
              return (
                <button
                  key={tId}
                  onClick={() => setUserSelectedTurnId(tId)}
                  className={`px-2 py-0.5 rounded-[4px] text-[10px] font-mono font-semibold transition-all ${
                    isSelected
                      ? 'bg-[#0052FF] text-white'
                      : 'bg-[#1E1E1E] text-[#71717A] border border-[#27272A] hover:text-[#FAFAFA]'
                  }`}
                >
                  Turn {idx + 1}
                </button>
              );
            })}
          </div>
        )}

        <span className="text-[10px] font-mono font-bold text-white bg-[#059669] border border-transparent px-2 py-0.5 rounded-[4px]">
          Live
        </span>
      </div>

      <div className="flex-1 relative bg-[#0A0A0A]">
        {isEmpty || activeNodes.length === 0 ? (
          <div className="h-full w-full flex flex-col items-center justify-center p-8 text-center">
            <div className="w-12 h-12 rounded-xl bg-[#141414] border border-[#27272A] flex items-center justify-center text-[#71717A] mb-3">
              <Share2 className="w-6 h-6 text-[#71717A]" />
            </div>
            {isIdle ? (
              <>
                <h4 className="text-sm font-semibold font-mono text-[#FAFAFA]">
                  Awaiting Workbench Query
                </h4>
                <p className="text-xs text-[#71717A] mt-1 max-w-sm">
                  Search for a product to see how it connects to its price, brand, return policy and related items.
                </p>
              </>
            ) : (
              <>
                <h4 className="text-sm font-semibold font-mono text-[#FAFAFA]">
                  Nothing matched: not in our catalog
                </h4>
                <p className="text-xs text-[#71717A] mt-1 max-w-sm">
                  The active query returned 0 catalog entities or policies. Search for items like &quot;65W charger and braided cable&quot; or &quot;A2 cow milk&quot; to inspect real-time 4-hop DAG relationships.
                </p>
              </>
            )}
          </div>
        ) : (
          <ReactFlowProvider>
            <ReactFlow
              key={`${activeTurn?.turnId || activeTurn?.id || 'idle'}-${activeTurn?.userQuery || 'init'}-${activeNodes.length}`}
              nodes={reactFlowNodes}
              edges={reactFlowEdges}
              nodeTypes={nodeTypes}
              onNodeClick={handleNodeClick}
              fitView
              fitViewOptions={{ padding: 0.22 }}
              attributionPosition="bottom-right"
            >
              <FlowFitViewHandler
                containerRef={containerRef}
                activeCount={reactFlowNodes.length}
                turnId={effectiveTurnId}
              />
              <Background color="#27272A" gap={16} />
              <Controls className="!bg-[#1E1E1E] !border !border-[#27272A] !rounded-lg [&_button]:!bg-[#1E1E1E] [&_button]:!border-b-[#27272A] [&_button]:!text-[#FAFAFA] [&_button:hover]:!bg-[#141414] [&_svg]:!fill-[#FAFAFA]" />
            </ReactFlow>
          </ReactFlowProvider>
        )}
      </div>
    </div>
  );
}
