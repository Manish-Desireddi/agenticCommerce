"use client";

import React, { useEffect, useState } from "react";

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
  Gauge
} from "lucide-react";
import { getApiBaseUrl } from '@/utils/apiConfig';

interface ArchitectureTelemetry {
  status: string;
  version: string;
  pillars?: Record<string, Record<string, any>>;
}

type FlowTone = 'default' | 'accent' | 'warn' | 'danger' | 'ok';

interface FlowStep {
  text: string;
  /** Short bullet lines shown inside the step, e.g. the possible outcomes. */
  options?: string[];
  tone?: FlowTone;
  /** Draw no connector above this step (starts a separate branch). */
  detached?: boolean;
}

const FLOW_TONE: Record<FlowTone, string> = {
  default: 'border-[#27272A] bg-[#141414]',
  accent: 'border-[#0052FF] bg-[#1E1E1E]',
  warn: 'border-[#D97706] bg-[#1E1E1E]',
  danger: 'border-[#DC2626] bg-[#1E1E1E]',
  ok: 'border-[#059669] bg-[#141414]',
};

// Plain HTML/CSS instead of an SVG: text stays at its real size and wraps with the screen, whatever the device or zoom.
function FlowDiagram({ title, steps, numbered = true }: { title: string; steps: FlowStep[]; numbered?: boolean }) {
  let n = 0;
  let branched = false;
  return (
    <figure className="bg-[#1E1E1E] border border-[#27272A] rounded-xl p-3 sm:p-6 m-0" aria-label={title}>
      <figcaption className="sr-only">{title}</figcaption>
      <ol className="mx-auto w-full max-w-md list-none p-0 m-0 flex flex-col">
        {steps.map((step, i) => {
          const showConnector = i > 0 && !step.detached;
          const gap = i > 0 && step.detached;
          if (step.detached) branched = true;
          const showNumber = numbered && !step.detached && !branched;
          if (showNumber) n += 1;
          return (
            <li key={i} className={`flex flex-col items-stretch ${gap ? 'mt-5' : ''}`}>
              {showConnector && (
                <span aria-hidden="true" className="self-center flex flex-col items-center py-0.5">
                  <span className="block w-px h-3 bg-[#3F3F46]" />
                  <span className="block w-0 h-0 border-x-[5px] border-x-transparent border-t-[6px] border-t-[#3F3F46]" />
                </span>
              )}
              <div className={`rounded-lg border px-3.5 py-3 text-[15px] leading-snug text-[#FAFAFA] ${FLOW_TONE[step.tone ?? 'default']}`}>
                <div className="flex items-start gap-2.5">
                  {showNumber && (
                    <span aria-hidden="true" className="shrink-0 mt-px w-5 h-5 rounded-full bg-[#27272A] text-[11px] font-mono font-bold text-[#A1A1AA] flex items-center justify-center">
                      {n}
                    </span>
                  )}
                  <span className="min-w-0 break-words">{step.text}</span>
                </div>
                {step.options && (
                  <ul className="mt-2 space-y-1 pl-1 text-sm text-[#A1A1AA] list-none">
                    {step.options.map((o) => (
                      <li key={o} className="flex gap-2"><span aria-hidden="true" className="text-[#52525B]">•</span><span className="min-w-0 break-words">{o}</span></li>
                    ))}
                  </ul>
                )}
              </div>
            </li>
          );
        })}
      </ol>
    </figure>
  );
}

export default function DocsPage() {
  const [telemetry, setTelemetry] = useState<ArchitectureTelemetry | null>(null);
  const [loadingTelemetry, setLoadingTelemetry] = useState<boolean>(true);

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

  const requestFlowSteps: FlowStep[] = [
    { text: 'You ask for something', tone: 'default' },
    { text: 'Quick check: simple asks are answered at once', tone: 'accent' },
    { text: 'Find matching products and policies', tone: 'warn' },
    { text: 'The agent picks the right tools', tone: 'accent' },
    { text: 'Limits check prices and refunds', tone: 'danger' },
    { text: 'You get the answer', tone: 'ok' },
  ];

  const matchCheckSteps: FlowStep[] = [
    { text: 'Your question' },
    { text: 'Look up our policies', tone: 'accent' },
    { text: 'Score how well each one matches', tone: 'accent' },
    { text: 'Then, depending on the score:', tone: 'warn', options: ['Strong: use it as it is', 'Unsure: search more widely', 'Weak: rephrase and retry'] },
    { text: 'Write the answer', tone: 'ok' },
  ];

  const paymentSteps: FlowStep[] = [
    { text: 'Start the order' },
    { text: 'Hold the stock', tone: 'accent' },
    { text: 'Take the test payment', tone: 'accent' },
    { text: 'Confirm the order', tone: 'ok' },
    { text: 'If any step fails', tone: 'danger', detached: true },
    { text: 'Undo the earlier steps, newest first', tone: 'danger' },
  ];

  const toolsSteps: FlowStep[] = [
    { text: 'An agent needs something' },
    { text: 'Looks at the shared list of tools', tone: 'accent' },
    { text: 'Calls one: search, hold a price, check stock', tone: 'accent' },
    { text: 'Gets a result back', tone: 'ok' },
  ];

  const memorySteps: FlowStep[] = [
    { text: 'This session: cart, haggling', detached: true },
    { text: 'Your history: orders, claims', detached: true, tone: 'accent' },
    { text: 'Your preferences: brands, specs', detached: true, tone: 'warn' },
  ];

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
              {sectionHeader(Gauge, '1. The big idea', 'AI decides, limits keep it safe')}
              <div className="space-y-3">
                <p className={cardText}>
                  An AI agent works out what you need and chooses how to help: search, compare, negotiate, check an order or assess a return. Fixed limits stop it going too far. It can't sell below cost, refund outside the policy or place an order for you.
                </p>
                <div className="grid grid-cols-1 md:grid-cols-3 gap-3">
                  <div className={card}>
                    <span className={cardTitle}>It looks things up</span>
                    <p className="text-xs text-[#71717A]">Prices, stock, orders and policies come from the store's records every time. An answer that doesn't match them is sent back.</p>
                  </div>
                  <div className={card}>
                    <span className={cardTitle}>Safe when something breaks</span>
                    <p className="text-xs text-[#71717A]">If the AI models are busy, the store says so and asks you to try again. It never makes up an answer.</p>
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
                <FlowDiagram title="How a question is answered" steps={requestFlowSteps} />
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
                <FlowDiagram title="Checking that a policy answer is trustworthy" steps={matchCheckSteps} />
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
                <FlowDiagram title="What happens when an order is placed" steps={paymentSteps} />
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
                <FlowDiagram title="How agents use shared tools" steps={toolsSteps} />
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
                <FlowDiagram title="What the agents remember" steps={memorySteps} numbered={false} />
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
    </div>
  );
}
