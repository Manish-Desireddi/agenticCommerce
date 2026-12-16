"use client";

import { useBodyScrollLock } from '@/hooks/useBodyScrollLock';
import React, { useEffect, useState } from "react";
import { createPortal } from "react-dom";

import { PageBanner } from '@/components/PageBanner';
import { BreadcrumbNav } from '@/components/BreadcrumbNav';
import {
  BookOpen,
  Database,
  Workflow,
  ShieldAlert,
  Cpu,
  Layers,
  RefreshCw,
  Sliders,
  Lock,
  GitBranch,
  Terminal,
  Activity,
  Gauge,
  Maximize2,
  ZoomIn,
  ZoomOut,
  X
} from "lucide-react";
import { getApiBaseUrl } from '@/utils/apiConfig';

interface ArchitectureTelemetry {
  status: string;
  version: string;
  pillars?: Record<string, Record<string, any>>;
}

interface MermaidDiagramProps {
  id: string;
  chart: string;
  title: string;
  onExpand?: (title: string, svg: string) => void;
}

function normalizeMermaidSvg(rawSvg: string): string {
  if (!rawSvg) return rawSvg;
  return rawSvg.replace(/<svg\b([^>]*?)>/i, (match, attrs) => {
    const vbMatch = attrs.match(/viewBox="([^"]+)"/i);
    let viewBoxAttr = "";
    if (vbMatch) {
      viewBoxAttr = `viewBox="${vbMatch[1]}"`;
    } else {
      const wMatch = attrs.match(/width="([0-9.]+)(?:px)?"/i);
      const hMatch = attrs.match(/height="([0-9.]+)(?:px)?"/i);
      if (wMatch && hMatch) {
        viewBoxAttr = `viewBox="0 0 ${wMatch[1]} ${hMatch[1]}"`;
      }
    }
    const cleanAttrs = attrs
      .replace(/\bwidth="[^"]*"/gi, "")
      .replace(/\bheight="[^"]*"/gi, "")
      .replace(/\bstyle="[^"]*"/gi, "")
      .replace(/\bviewBox="[^"]*"/gi, "")
      .trim();

    return `<svg ${cleanAttrs} ${viewBoxAttr}  width="100%">`;
  }).replace(/style="[^"]*max-width:[^"]*"/gi, "");
}

// Natural pixel width of the rendered diagram. Used as a cap so small diagrams
// are not scaled past their intended size, and as the floor on phones so text
// stays readable inside the horizontal scroller.
function naturalSvgWidth(svg: string): number {
  const vb = svg.match(/viewBox="[-\d.]+\s+[-\d.]+\s+([\d.]+)\s+[\d.]+"/i);
  const w = vb ? Math.round(parseFloat(vb[1])) : 0;
  return w > 0 ? w : 640;
}

function MermaidDiagram({ id, chart, title, onExpand }: MermaidDiagramProps) {
  const [svgHtml, setSvgHtml] = useState<string>('');
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let isMounted = true;
    const renderChart = async () => {
      try {
        const mermaid = (await import('mermaid')).default;
        mermaid.initialize({
          startOnLoad: false,
          theme: 'dark',
          securityLevel: 'loose',
          flowchart: { useMaxWidth: false, htmlLabels: false, curve: 'basis', wrappingWidth: 170, padding: 12 },
          sequence: { useMaxWidth: false },
          themeVariables: {
            darkMode: true,
            background: '#0A0A0A',
            primaryColor: '#141414',
            primaryBorderColor: '#0052FF',
            primaryTextColor: '#FAFAFA',
            secondaryColor: '#1E1E1E',
            secondaryBorderColor: '#27272A',
            secondaryTextColor: '#FAFAFA',
            tertiaryColor: '#0A0A0A',
            tertiaryBorderColor: '#27272A',
            tertiaryTextColor: '#FAFAFA',
            lineColor: '#0052FF',
            textColor: '#FAFAFA',
            mainBkg: '#141414',
            nodeBorder: '#0052FF',
            nodeTextColor: '#FAFAFA',
            edgeLabelBackground: '#1E1E1E',
            fontSize: '16px',
            fontFamily: 'ui-sans-serif, system-ui, sans-serif',
          }
        });
        const uniqueId = `mermaid-${id}-${Math.random().toString(36).substring(2, 9)}`;
        const { svg } = await mermaid.render(uniqueId, chart.trim());
        if (isMounted) {
          setSvgHtml(normalizeMermaidSvg(svg));
          setError(null);
        }
      } catch (err: any) {
        if (isMounted) {
          setError(err?.message || 'Failed to render diagram');
        }
      }
    };
    renderChart();
    return () => {
      isMounted = false;
    };
  }, [id, chart]);

  return (
    <div className="relative group bg-[#1E1E1E] border border-[#27272A] rounded-xl p-2 sm:p-6 max-w-full min-w-0">
      <div className="flex items-center justify-between gap-2 mb-3">
        <div className="flex sm:hidden items-center">
          <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded bg-[#141414] border border-[#27272A] text-[10px] text-[#71717A] font-mono">
            Swipe sideways, or tap Expand
          </span>
        </div>
        {onExpand && svgHtml && (
          <button
            type="button"
            onClick={() => onExpand(title, svgHtml)}
            className="ml-auto inline-flex items-center gap-1.5 px-2.5 py-1 text-[11px] font-mono font-medium rounded-md bg-[#141414] hover:bg-[#262626] text-[#71717A] hover:text-[#FAFAFA] border border-[#27272A] transition-colors cursor-pointer"
            title="Expand diagram to fullscreen"
            aria-label="Expand diagram to fullscreen"
          >
            <Maximize2 className="w-3.5 h-3.5 shrink-0 text-[#0052FF]" />
            <span>Expand Diagram</span>
          </button>
        )}
      </div>

      {error ? (
        <div className="text-xs text-rose-400 p-4 text-center font-mono">
          This diagram could not be shown.
        </div>
      ) : svgHtml ? (
        <div className="w-full overflow-x-auto py-3">
          <div
            className="mx-auto w-max sm:w-full sm:max-w-[var(--dw)] [&_svg]:!h-auto [&_svg]:!w-[var(--dwm)] [&_svg]:!max-w-none sm:[&_svg]:!w-full"
            style={{
              '--dw': `${Math.min(naturalSvgWidth(svgHtml), 1100)}px`,
              '--dwm': `${Math.min(naturalSvgWidth(svgHtml), 720)}px`,
            } as React.CSSProperties}
            dangerouslySetInnerHTML={{ __html: svgHtml }}
          />
        </div>
      ) : (
        <div className="w-full h-48 skeleton-shimmer rounded-lg flex items-center justify-center text-xs text-[#71717A]">
          Loading diagram...
        </div>
      )}
    </div>
  );
}


function DiagramLightbox({
  title,
  svgHtml,
  onClose,
}: {
  title: string;
  svgHtml: string;
  onClose: () => void;
}) {
  const [zoom, setZoom] = useState<number>(1.5);

  useBodyScrollLock(true);
  useEffect(() => {
    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose();
    };
    window.addEventListener('keydown', handleKeyDown);
    return () => window.removeEventListener('keydown', handleKeyDown);
  }, [onClose]);

  if (typeof document === 'undefined') return null;

  return createPortal(
    <div
      className="fixed inset-0 z-[200] flex flex-col bg-[#0A0A0A] p-4 sm:p-6 overflow-hidden animate-fade-in"
      role="dialog"
      aria-modal="true"
      aria-label={title}
    >
      <div className="flex items-center justify-between pb-3 border-b border-[#27272A] shrink-0">
        <div className="flex items-center gap-2.5">
          <div className="w-8 h-8 rounded-lg bg-[#1E1E1E] border border-[#27272A] flex items-center justify-center text-[#0052FF]">
            <Workflow className="w-4 h-4" />
          </div>
          <div>
            <h3 className="text-sm font-bold text-[#FAFAFA]">{title}</h3>
            <p className="text-[11px] text-[#71717A] font-mono">Diagram view • Zoom {Math.round(zoom * 100)}%</p>
          </div>
        </div>

        <div className="flex items-center gap-2">
          <div className="flex items-center border border-[#27272A] rounded-lg bg-[#1E1E1E] overflow-hidden">
            <button
              type="button"
              onClick={() => setZoom((prev) => Math.max(0.5, Math.round((prev - 0.25) * 100) / 100))}
              className="p-2 text-[#71717A] hover:text-[#FAFAFA] hover:bg-[#141414] transition-colors cursor-pointer"
              title="Zoom Out"
              aria-label="Zoom Out"
            >
              <ZoomOut className="w-4 h-4" />
            </button>
            <span className="px-2 text-xs font-mono text-[#A1A1AA] border-x border-[#27272A]">
              {Math.round(zoom * 100)}%
            </span>
            <button
              type="button"
              onClick={() => setZoom((prev) => Math.min(3.0, Math.round((prev + 0.25) * 100) / 100))}
              className="p-2 text-[#71717A] hover:text-[#FAFAFA] hover:bg-[#141414] transition-colors cursor-pointer"
              title="Zoom In"
              aria-label="Zoom In"
            >
              <ZoomIn className="w-4 h-4" />
            </button>
          </div>

          <button
            type="button"
            onClick={() => setZoom(1)}
            className="px-2.5 py-1.5 text-xs font-mono text-[#71717A] hover:text-[#FAFAFA] bg-[#1E1E1E] hover:bg-[#141414] border border-[#27272A] rounded-lg transition-colors cursor-pointer"
            title="Reset Zoom"
          >
            Reset
          </button>

          <button
            type="button"
            onClick={onClose}
            className="p-2 text-[#71717A] hover:text-[#FAFAFA] bg-[#1E1E1E] hover:bg-[#141414] border border-[#27272A] rounded-lg transition-colors cursor-pointer"
            title="Close Lightbox"
            aria-label="Close Lightbox"
          >
            <X className="w-4 h-4" />
          </button>
        </div>
      </div>

      <div className="flex-1 w-full max-w-5xl mx-auto overflow-auto flex items-center justify-center p-4">
        <div
          className="transition-transform duration-150 origin-center max-w-none [&_svg]:max-w-none [&_svg]:h-auto"
          style={{ transform: `scale(${zoom})` }}
          dangerouslySetInnerHTML={{ __html: svgHtml }}
        />
      </div>
    </div>,
    document.body
  );
}

export default function DocsPage() {
  const [telemetry, setTelemetry] = useState<ArchitectureTelemetry | null>(null);
  const [loadingTelemetry, setLoadingTelemetry] = useState<boolean>(true);
  const [lightboxDiagram, setLightboxDiagram] = useState<{ title: string; svg: string } | null>(null);

  const fetchTelemetry = async () => {
    try {
      setLoadingTelemetry(true);
      const res = await fetch(`${getApiBaseUrl()}/architecture/telemetry`);
      if (res.ok) setTelemetry(await res.json());
    } catch {
      // The page is readable without live counts.
    } finally {
      setLoadingTelemetry(false);
    }
  };

  useEffect(() => {
    fetchTelemetry();
  }, []);

  const expand = (t: string, svg: string) => setLightboxDiagram({ title: t, svg });

  // Vertical flows with short labels: they fit a phone screen at full text size.
  const requestFlowDiagram = `
flowchart TD
    Q["You ask for something"] --> IR["Quick check: simple asks are answered at once"]
    IR --> RET["Find matching products and policies"]
    RET --> AG["The agent picks the right tools"]
    AG --> FW["Rules check prices and refunds"]
    FW --> ANS["You get the answer"]

    style Q fill:#141414,stroke:#27272A,color:#FAFAFA
    style IR fill:#1E1E1E,stroke:#0052FF,color:#FAFAFA
    style RET fill:#1E1E1E,stroke:#D97706,color:#FAFAFA
    style AG fill:#1E1E1E,stroke:#0052FF,color:#FAFAFA
    style FW fill:#1E1E1E,stroke:#DC2626,color:#FAFAFA
    style ANS fill:#141414,stroke:#059669,color:#FAFAFA
  `;

  const matchCheckDiagram = `
flowchart TD
    Q["Your question"] --> R["Look up our policies"]
    R --> G["Score how well each one matches"]
    G --> D["Strong: use it as it is<br/>Unsure: search more widely<br/>Weak: rephrase and retry"]
    D --> OUT["Write the answer"]
  `;

  const paymentDiagram = `
flowchart TD
    S["Start the order"] --> R["Hold the stock"]
    R --> P["Take the test payment"]
    P --> C["Confirm the order"]
    C ~~~ F["If any step fails"]
    F --> U["Undo the earlier steps, newest first"]

    style F fill:#1E1E1E,stroke:#DC2626,color:#FAFAFA
    style U fill:#1E1E1E,stroke:#DC2626,color:#FAFAFA
  `;

  const memoryDiagram = `
flowchart TD
    subgraph AG["The agent remembers"]
      direction TB
      M1["This session: cart and haggling"] ~~~ M2["Your history: orders and claims"] ~~~ M3["Your preferences: brands and specs"]
    end
  `;

  const toolsDiagram = `
flowchart TD
    A["An agent needs something"] --> L["Looks at the shared list of tools"]
    L --> T["Calls one: search, hold a price, check stock"]
    T --> R["Gets a result back"]
  `;

  const stats = [
    { label: 'Saved agent steps', value: telemetry?.pillars?.['2_checkpointed_react_state_machine']?.persisted_checkpoints_count ?? 0 },
    { label: 'Past cases remembered', value: telemetry?.pillars?.['6_three_tier_memory_engine']?.l2_episodic_memory_records ?? 0 },
    { label: 'Preferences remembered', value: telemetry?.pillars?.['6_three_tier_memory_engine']?.l3_semantic_memory_facts ?? 0 },
    { label: 'Tools agents can use', value: telemetry?.pillars?.['3_json_rpc_2_mcp_server']?.registered_tools_count ?? 7 },
  ];

  const sectionShell = 'bg-[#141414] p-3 sm:p-6 rounded-xl border border-[#27272A] space-y-4';
  const card = 'p-3.5 bg-[#1E1E1E] border border-[#27272A] rounded-lg space-y-1';
  const cardTitle = 'font-bold text-[#FAFAFA] text-sm flex items-center gap-2';
  const cardText = 'text-xs sm:text-sm text-[#A1A1AA]';

  const sectionHeader = (Icon: typeof Gauge, title: string, subtitle: string) => (
    <div className="flex items-center gap-3 border-b border-[#27272A] pb-3">
      <div className="p-2 bg-[#1E1E1E] text-[#0052FF] border border-[#27272A] rounded-lg">
        <Icon className="w-5 h-5" />
      </div>
      <div>
        <h2 className="text-lg font-bold text-blade-text-primary">{title}</h2>
        <span className="text-xs text-[#71717A]">{subtitle}</span>
      </div>
    </div>
  );

  return (
    <div className="min-h-screen bg-blade-canvas-bg text-blade-text-primary flex flex-col font-sans selection:bg-[#0052FF] selection:text-white break-words">
      <div className="flex-1 w-full max-w-[94vw] 2xl:max-w-[1680px] mx-auto px-2 sm:px-8 lg:px-12 py-6 space-y-6">
        <main className="flex-1 flex flex-col gap-6 w-full max-w-full overflow-visible space-y-0">
          <BreadcrumbNav items={[{ label: 'How It Works' }]} />

          <PageBanner
            title="How It Works"
            description="A plain-language tour of what happens behind the store: how questions get answered, how money is protected, and what the agents remember. This is a demo store, so nothing here involves real money."
            badgeText="Guide"
            BadgeIcon={BookOpen}
          />

          <div className="bg-[#141414] p-5 sm:p-6 rounded-xl border border-[#27272A] space-y-4">
            <div className="flex flex-col sm:flex-row items-start sm:items-center justify-between gap-4">
              <div className="flex items-center gap-3">
                <Activity className="w-5 h-5 text-[#0052FF]" />
                <div>
                  <h3 className="font-bold text-base text-blade-text-primary">Live activity</h3>
                  <p className="text-xs text-[#71717A]">Counts from the running demo, refreshed on request.</p>
                </div>
              </div>
              <div className="flex items-center gap-2">
                <span className="inline-flex items-center px-2.5 py-0.5 rounded-full text-xs font-semibold bg-[#059669] text-white border-transparent">
                  {telemetry?.status ? 'Online' : 'No data yet'}
                </span>
                <button
                  onClick={fetchTelemetry}
                  disabled={loadingTelemetry}
                  className="inline-flex items-center gap-2 px-3 py-1.5 text-xs font-medium text-blade-text-muted hover:text-blade-text-primary border border-[#27272A] rounded-lg bg-[#1E1E1E] hover:bg-[#141414] transition-colors cursor-pointer"
                >
                  <RefreshCw className={`w-3.5 h-3.5 ${loadingTelemetry ? 'animate-spin' : ''}`} />
                  Refresh
                </button>
              </div>
            </div>
            <div className="grid grid-cols-2 sm:grid-cols-4 gap-4 pt-3 border-t border-[#27272A] text-xs">
              {stats.map((stat) => (
                <div key={stat.label} className="bg-[#1E1E1E] p-3 rounded-lg border border-[#27272A]">
                  <span className="text-blade-text-muted block text-[11px]">{stat.label}</span>
                  <span className="text-base font-bold text-blade-text-primary font-mono">{stat.value}</span>
                </div>
              ))}
            </div>
          </div>

          <div className="space-y-6">
            <section className={sectionShell}>
              {sectionHeader(Gauge, '1. The big idea', 'Rules decide, AI explains')}
              <div className="space-y-3">
                <p className={cardText}>
                  Agents here search the catalog, negotiate prices, split payments and settle returns. Fixed rules decide anything involving money or eligibility. The AI only explains the result in plain words.
                </p>
                <div className="grid grid-cols-1 md:grid-cols-3 gap-3">
                  <div className={card}>
                    <span className={cardTitle}>Simple asks are instant</span>
                    <p className="text-xs text-[#71717A]">Order tracking, price checks and common questions are answered directly, without waiting for an AI model.</p>
                  </div>
                  <div className={card}>
                    <span className={cardTitle}>Safe when something breaks</span>
                    <p className="text-xs text-[#71717A]">If a service is down, the store tells you to try again rather than guessing with your money.</p>
                  </div>
                  <div className={card}>
                    <span className={cardTitle}>Return rules are fixed</span>
                    <p className="text-xs text-[#71717A]">Fresh food, clothing and electronics each have their own return window, and the database enforces it.</p>
                  </div>
                </div>
              </div>
            </section>

            <section className={sectionShell}>
              {sectionHeader(Layers, '2. How a question is answered', 'From your message to a reply')}
              <div className="space-y-4">
                <p className={cardText}>
                  Every request follows the same path, so the answer is quick for simple asks and careful for anything that touches money.
                </p>
                <MermaidDiagram id="request-flow" chart={requestFlowDiagram} title="How a question is answered" onExpand={expand} />
                <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
                  <div className={card}>
                    <h4 className={cardTitle}><Activity className="w-4 h-4 text-[#0052FF]" /> Quick check first</h4>
                    <p className="text-xs text-[#71717A]">Plain patterns such as order numbers or price questions are recognised in a fraction of a millisecond and answered straight away.</p>
                  </div>
                  <div className={card}>
                    <h4 className={cardTitle}><Terminal className="w-4 h-4 text-[#0052FF]" /> One connection to the AI</h4>
                    <p className="text-xs text-[#71717A]">The server keeps a single reusable connection to the AI provider and retries politely if it is busy, which keeps replies fast.</p>
                  </div>
                </div>
                <MermaidDiagram id="match-check" chart={matchCheckDiagram} title="Checking that a policy answer is trustworthy" onExpand={expand} />
                <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
                  <div className={card}>
                    <h4 className={cardTitle}><Database className="w-4 h-4 text-[#0052FF]" /> It checks its own sources</h4>
                    <p className="text-xs text-[#71717A]">Each policy it finds gets a confidence score. Strong matches are used as they are, middling ones trigger a wider search, and weak ones make it rephrase the question.</p>
                  </div>
                  <div className={card}>
                    <h4 className={cardTitle}><Sliders className="w-4 h-4 text-[#0052FF]" /> A fixed space for each part</h4>
                    <p className="text-xs text-[#71717A]">The AI is given a set amount of room for instructions, your question, the policies and the conversation, so long chats never overflow.</p>
                  </div>
                </div>
              </div>
            </section>

            <section className={sectionShell}>
              {sectionHeader(GitBranch, '3. Payments and returns', 'Every step is recorded, so mistakes can be undone')}
              <div className="space-y-4">
                <p className={cardText}>
                  Orders can be split across payments, repeated on a schedule, or refunded after a return. If any step fails, the earlier steps are reversed in the opposite order.
                </p>
                <MermaidDiagram id="payment-flow" chart={paymentDiagram} title="What happens when an order is placed" onExpand={expand} />
                <div className="grid grid-cols-1 md:grid-cols-3 gap-3">
                  <div className={card}>
                    <span className={cardTitle}>Undo when something fails</span>
                    <p className="text-xs text-[#71717A]">Each step is written to two places. A failed payment rolls the order back and leaves a receipt of what was undone.</p>
                  </div>
                  <div className={card}>
                    <span className={cardTitle}>Resume where it stopped</span>
                    <p className="text-xs text-[#71717A]">Agent progress is saved after every step, so an interrupted negotiation continues instead of starting over.</p>
                  </div>
                  <div className={card}>
                    <span className={cardTitle}>Your data stays yours</span>
                    <p className="text-xs text-[#71717A]">Orders, carts and saved payments are locked to your account at the database level. Other shoppers cannot see them.</p>
                  </div>
                </div>
                <MermaidDiagram id="tools" chart={toolsDiagram} title="How agents use shared tools" onExpand={expand} />
                <div className={card}>
                  <h4 className={cardTitle}><Terminal className="w-4 h-4 text-[#0052FF]" /> A shared list of tools</h4>
                  <p className="text-xs text-[#71717A]">Agents find and call tools through an open standard called MCP, so different agents can work together without custom wiring.</p>
                </div>
              </div>
            </section>

            <section className={sectionShell}>
              {sectionHeader(Cpu, '4. What the agents remember', 'Three kinds of memory, plus privacy protection')}
              <div className="space-y-4">
                <p className={cardText}>
                  Agents keep context in three places, so they can pick up where you left off without storing more than they need.
                </p>
                <MermaidDiagram id="memory" chart={memoryDiagram} title="What the agents remember" onExpand={expand} />
                <div className="grid grid-cols-1 md:grid-cols-3 gap-3">
                  <div className={card}>
                    <span className={cardTitle}>This session</span>
                    <p className="text-xs text-[#71717A]">Your cart and any price haggling in progress. It is cleared after two hours.</p>
                  </div>
                  <div className={card}>
                    <span className={cardTitle}>Your history</span>
                    <p className="text-xs text-[#71717A]">Past orders and how earlier claims were settled, kept in the database.</p>
                  </div>
                  <div className={card}>
                    <span className={cardTitle}>Your preferences</span>
                    <p className="text-xs text-[#71717A]">Brands and specs you like, stored so search can match what you mean, not only what you type.</p>
                  </div>
                </div>
                <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
                  <div className={card}>
                    <h4 className={cardTitle}><Lock className="w-4 h-4 text-[#0052FF]" /> Personal details are hidden from the AI</h4>
                    <p className="text-xs text-[#71717A]">Emails, phone numbers, card numbers, PAN and Aadhaar are swapped for placeholders before anything is sent to the AI, then restored in your reply.</p>
                  </div>
                  <div className={card}>
                    <h4 className={cardTitle}><ShieldAlert className="w-4 h-4 text-[#0052FF]" /> Agents check each other&apos;s messages</h4>
                    <p className="text-xs text-[#71717A]">Messages passed between agents are scanned for attempts to trick them, such as hidden instructions or look-alike characters.</p>
                  </div>
                </div>
              </div>
            </section>

            <section className={sectionShell}>
              {sectionHeader(Workflow, '5. Return and refund rules', 'Worked examples the rules are tested against')}
              <div className="space-y-3">
                <p className={cardText}>
                  These examples come from the automated tests that run on every change to the code.
                </p>
                <div className="overflow-x-auto border border-[#27272A] rounded-lg">
                  <table className="w-full min-w-[520px] text-left text-xs">
                    <thead className="bg-[#1E1E1E] text-[#71717A] border-b border-[#27272A]">
                      <tr>
                        <th className="py-2.5 px-3">Situation</th>
                        <th className="py-2.5 px-3">Rule</th>
                        <th className="py-2.5 px-3">Example</th>
                        <th className="py-2.5 px-3">Result</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-[#27272A] text-[#A1A1AA]">
                      <tr>
                        <td className="py-2.5 px-3 text-[#FAFAFA] font-semibold">Spoiled dairy or bakery</td>
                        <td className="py-2.5 px-3">24-hour life, no returns</td>
                        <td className="py-2.5 px-3">Spoiled after 18 hours</td>
                        <td className="py-2.5 px-3 text-emerald-400 font-bold">Full credit, no return needed</td>
                      </tr>
                      <tr>
                        <td className="py-2.5 px-3 text-[#FAFAFA] font-semibold">Food claim made too late</td>
                        <td className="py-2.5 px-3">Over 24 hours is declined</td>
                        <td className="py-2.5 px-3">Claim made at 48 hours</td>
                        <td className="py-2.5 px-3 text-emerald-400 font-bold">Declined, window closed</td>
                      </tr>
                      <tr>
                        <td className="py-2.5 px-3 text-[#FAFAFA] font-semibold">Open-box return for store credit</td>
                        <td className="py-2.5 px-3">Credit up to full price</td>
                        <td className="py-2.5 px-3">Returned on day 15</td>
                        <td className="py-2.5 px-3 text-emerald-400 font-bold">100% credit, no fee</td>
                      </tr>
                      <tr>
                        <td className="py-2.5 px-3 text-[#FAFAFA] font-semibold">Open-box return for a bank refund</td>
                        <td className="py-2.5 px-3">15% restocking fee</td>
                        <td className="py-2.5 px-3">₹32,999 item, day 15</td>
                        <td className="py-2.5 px-3 text-emerald-400 font-bold">₹28,049.15 refunded</td>
                      </tr>
                      <tr>
                        <td className="py-2.5 px-3 text-[#FAFAFA] font-semibold">Bargaining on cheap items</td>
                        <td className="py-2.5 px-3">Under ₹1,000 needs a ₹1,000 bundle</td>
                        <td className="py-2.5 px-3">10 units at ₹120 (₹1,200)</td>
                        <td className="py-2.5 px-3 text-emerald-400 font-bold">Negotiation allowed, up to 15% off</td>
                      </tr>
                    </tbody>
                  </table>
                </div>
              </div>
            </section>
          </div>
        </main>
      </div>
      {lightboxDiagram && (
        <DiagramLightbox
          title={lightboxDiagram.title}
          svgHtml={lightboxDiagram.svg}
          onClose={() => setLightboxDiagram(null)}
        />
      )}
    </div>
  );
}
