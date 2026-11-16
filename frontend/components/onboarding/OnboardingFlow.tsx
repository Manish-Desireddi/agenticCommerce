'use client';

import React from 'react';
import { motion, type Variants } from 'framer-motion';
import { ScrollProgressBar } from './ScrollProgressBar';
import { AnimatedSection } from './AnimatedSection';
import { ElementalBackground } from './ElementalBackground';
import { InteractiveWalkthroughPlayer } from './InteractiveWalkthroughPlayer';
import { MagneticButton } from '@/components/primitives/MagneticButton';
import {
  Network,
  ShoppingBag,
  Scale,
  ShieldCheck,
  CalendarClock,
  Database,
  ArrowRight,
  ArrowDown,
  CheckCircle2,
  Sliders,
  Cpu
} from 'lucide-react';
import Link from 'next/link';
import { useConfig } from '@/context/ConfigContext';
import { formatINR } from '@/utils/formatters';

const staggerContainer: Variants = {
  hidden: {},
  visible: {
    transition: { staggerChildren: 0.12, delayChildren: 0.1 },
  },
};

const staggerItem: Variants = {
  hidden: { opacity: 0, y: 24 },
  visible: {
    opacity: 1,
    y: 0,
    transition: { duration: 0.6, ease: [0.32, 0.72, 0, 1] },
  },
};

export const OnboardingFlow: React.FC = () => {
  const [isMounted, setIsMounted] = React.useState(false);
  const { singleLimitInr, dailyCapInr, catalogTotalCount } = useConfig();
  const singleLimit = singleLimitInr || 250000;
  const dailyCap = dailyCapInr || 500000;
  const totalCountDisplay = catalogTotalCount ? catalogTotalCount.toLocaleString('en-IN') : '10,032';

  React.useEffect(() => {
    setIsMounted(true);
  }, []);

  if (!isMounted) return null;

  return (
    <div className="relative min-h-screen bg-[#0A0A0A] text-[#A1A1AA]">
      <ElementalBackground />
      <ScrollProgressBar />

      {/* ─── Section 1: Hero & System Architecture ─── */}
      <section className="relative z-10 flex items-center justify-center px-4 sm:px-6 pt-10 pb-6">
        <motion.div
          initial="hidden"
          animate="visible"
          variants={staggerContainer}
          className="max-w-4xl text-center space-y-4"
        >
          <motion.div variants={staggerItem}>
            <span className="inline-flex items-center gap-2 px-3.5 py-1.5 rounded-full bg-[#141414] text-blade-primary-accent text-[11px] font-mono font-semibold uppercase tracking-widest border border-[#27272A]">
              <Network className="w-3.5 h-3.5" />
              Agentic Commerce Engine &bull; System Walkthrough
            </span>
          </motion.div>

          <motion.h1
            variants={staggerItem}
            className="text-2xl sm:text-4xl lg:text-5xl font-bold leading-tight tracking-tight text-[#FAFAFA]"
          >
            Shop with agents{' '}
            <span className="text-blade-primary-accent">you can</span>{' '}
            <span className="text-blade-primary-accent">check</span>
          </motion.h1>

          <motion.p
            variants={staggerItem}
            className="text-sm sm:text-base text-[#A1A1AA] max-w-2xl mx-auto leading-relaxed"
          >
            Explore the four foundational pillars of our production multi-agent commerce architecture.
            Test live hybrid vector retrieval, bilateral price bargaining, multi-tranche escrow settlement,
            and deterministic post-purchase policy adjudication with 1-click live scenario deep-links.
          </motion.p>

          <motion.div variants={staggerItem}>
            <div className="flex flex-wrap items-center justify-center gap-3 sm:gap-6 text-xs font-mono text-[#A1A1AA] pt-1">
              <span className="flex items-center gap-1.5 bg-[#1E1E1E] px-3 py-1.5 rounded-md border border-[#27272A]">
                <Database className="w-3.5 h-3.5 text-blade-primary-accent" /> {totalCountDisplay} Unique SKUs
              </span>
              <span className="flex items-center gap-1.5 bg-[#1E1E1E] px-3 py-1.5 rounded-md border border-[#27272A]">
                <Cpu className="w-3.5 h-3.5 text-blade-primary-accent" /> pgvector + FTS Hybrid
              </span>
              <span className="flex items-center gap-1.5 bg-[#1E1E1E] px-3 py-1.5 rounded-md border border-[#27272A]">
                <ShieldCheck className="w-3.5 h-3.5 text-blade-primary-accent" /> Zero-Mock Gating
              </span>
            </div>
          </motion.div>
        </motion.div>
      </section>

      {/* ─── Section 2: 4-Stage Interactive System Walkthrough ─── */}
      <AnimatedSection className="relative z-10 px-4 sm:px-6 py-6">
        <div className="max-w-6xl mx-auto space-y-12">
          <div className="text-center space-y-3">
            <span className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full bg-[#141414] text-blade-primary-accent text-[10px] font-mono font-semibold uppercase tracking-widest border border-[#27272A]">
              <Sliders className="w-3 h-3" /> 4-Stage Interactive Architecture
            </span>
            <h2 className="text-2xl sm:text-4xl font-bold text-[#FAFAFA]">
              Core Engine <span className="text-blade-primary-accent">Workflows</span>
            </h2>
            <p className="text-[#A1A1AA] max-w-2xl mx-auto text-sm leading-relaxed">
              Each stage is wired end-to-end to our live cloud infrastructure. Select any scenario below to inject real payloads into the running engine.
            </p>
          </div>

          {/* Interactive Walkthrough Player */}
          <InteractiveWalkthroughPlayer />

          <div className="grid grid-cols-1 md:grid-cols-2 gap-4 lg:gap-5">
            {/* Stage 1: Smart Catalog Search & Discovery */}
            <div className="p-4 sm:p-5 rounded-lg bg-[#141414] border border-[#27272A] hover:border-[#0052FF] transition-all flex flex-col justify-between space-y-4 relative overflow-hidden group">
              <div className="space-y-4">
                <div className="flex items-center justify-between">
                  <span className="text-[10px] font-mono text-white bg-[#0052FF] px-2.5 py-1 rounded font-bold">
                    STAGE 01 &bull; SEARCH
                  </span>
                  <span className="text-[11px] font-mono text-[#A1A1AA]">Hybrid Retrieval</span>
                </div>
                <div>
                  <h3 className="text-lg font-bold text-[#FAFAFA] flex items-center gap-2">
                    <Database className="w-5 h-5 text-blade-primary-accent" />
                    Smart Catalog Search &amp; Discovery
                  </h3>
                  <p className="text-xs text-[#A1A1AA] mt-2 leading-relaxed">
                    Search natural-language queries across {totalCountDisplay} products. Set hard price caps (like 'under ₹5,000') and explore matching bundles with instant similarity scoring.
                  </p>
                </div>
                <div className="space-y-2 pt-2 border-t border-[#27272A]">
                  <div className="flex items-center justify-between text-xs font-mono">
                    <span className="text-[#A1A1AA]">Target Scenario:</span>
                    <span className="text-[#FAFAFA]">boAt earbuds under ₹5,000</span>
                  </div>
                  <div className="flex items-center justify-between text-xs font-mono">
                    <span className="text-[#A1A1AA]">Pipeline Latency:</span>
                    <span className="text-blade-primary-accent">&lt; 50ms P95</span>
                  </div>
                  <div className="flex items-center justify-between text-xs font-mono">
                    <span className="text-[#A1A1AA]">Noise Gate:</span>
                    <span className="text-[#059669]">Strict &lt; 35.0% Refusal</span>
                  </div>
                </div>
              </div>

              <Link
                href="/?q=boAt%20earbuds%20under%205000"
                className="w-full py-3 px-4 rounded-md bg-[#1E1E1E] hover:bg-[#262626] border border-[#27272A] hover:border-[#0052FF] text-blade-primary-accent font-mono text-xs font-semibold flex items-center justify-center gap-2 transition-all cursor-pointer"
              >
                <span>Launch Live Scenario &rarr;</span>
                <ArrowRight className="w-3.5 h-3.5 transition-transform group-hover:translate-x-1" />
              </Link>
            </div>

            {/* Stage 2: Automated Price Negotiation */}
            <div className="p-4 sm:p-5 rounded-lg bg-[#141414] border border-[#27272A] hover:border-[#0052FF] transition-all flex flex-col justify-between space-y-4 relative overflow-hidden group">
              <div className="space-y-4">
                <div className="flex items-center justify-between">
                  <span className="text-[10px] font-mono text-white bg-[#0052FF] px-2.5 py-1 rounded font-bold">
                    STAGE 02 &bull; NEGOTIATION
                  </span>
                  <span className="text-[11px] font-mono text-[#A1A1AA]">Bargaining</span>
                </div>
                <div>
                  <h3 className="text-lg font-bold text-[#FAFAFA] flex items-center gap-2">
                    <Scale className="w-5 h-5 text-blade-primary-accent" />
                    Automated Price Negotiation
                  </h3>
                  <p className="text-xs text-[#A1A1AA] mt-2 leading-relaxed">
                    Ask for volume discounts on bulk and multi-item orders. The engine calculates fair pricing within safe merchant margins and locks your negotiated rate with a timed lease.
                  </p>
                </div>
                <div className="space-y-2 pt-2 border-t border-[#27272A]">
                  <div className="flex items-center justify-between text-xs font-mono">
                    <span className="text-[#A1A1AA]">Target Scenario:</span>
                    <span className="text-[#FAFAFA]">Volume Bundle Discount</span>
                  </div>
                  <div className="flex items-center justify-between text-xs font-mono">
                    <span className="text-[#A1A1AA]">Margin Guardrail:</span>
                    <span className="text-[#FAFAFA]">Strict Floor Verification</span>
                  </div>
                  <div className="flex items-center justify-between text-xs font-mono">
                    <span className="text-[#A1A1AA]">Lease Protocol:</span>
                    <span className="text-[#059669]">HMAC-Signed Lease TTL</span>
                  </div>
                </div>
              </div>

              <Link
                href="/products?negotiate=true"
                className="w-full py-3 px-4 rounded-md bg-[#1E1E1E] hover:bg-[#262626] border border-[#27272A] hover:border-[#0052FF] text-blade-primary-accent font-mono text-xs font-semibold flex items-center justify-center gap-2 transition-all cursor-pointer"
              >
                <span>Launch Live Scenario &rarr;</span>
                <ArrowRight className="w-3.5 h-3.5 transition-transform group-hover:translate-x-1" />
              </Link>
            </div>

            {/* Stage 3: Milestone-Safe Split Payments */}
            <div className="p-4 sm:p-5 rounded-lg bg-[#141414] border border-[#27272A] hover:border-[#0052FF] transition-all flex flex-col justify-between space-y-4 relative overflow-hidden group">
              <div className="space-y-4">
                <div className="flex items-center justify-between">
                  <span className="text-[10px] font-mono text-white bg-[#059669] px-2.5 py-1 rounded font-bold">
                    STAGE 03 &bull; SETTLEMENT
                  </span>
                  <span className="text-[11px] font-mono text-[#A1A1AA]">Split Payments</span>
                </div>
                <div>
                  <h3 className="text-lg font-bold text-[#FAFAFA] flex items-center gap-2">
                    <CalendarClock className="w-5 h-5 text-emerald-400" />
                    Milestone-Safe Split Payments
                  </h3>
                  <p className="text-xs text-[#A1A1AA] mt-2 leading-relaxed">
                    Pay in up to 3 milestone tranches for orders up to ₹40,000, or check out instantly with your store credit wallet. Every order includes GST breakdowns and digital receipts.
                  </p>
                </div>
                <div className="space-y-2 pt-2 border-t border-[#27272A]">
                  <div className="flex items-center justify-between text-xs font-mono">
                    <span className="text-[#A1A1AA]">Target Scenario:</span>
                    <span className="text-[#FAFAFA]">Inline Checkout &amp; Escrow</span>
                  </div>
                  <div className="flex items-center justify-between text-xs font-mono">
                    <span className="text-[#A1A1AA]">High-Ticket Tranches:</span>
                    <span className="text-[#059669]">&le; ₹40,000 Milestones</span>
                  </div>
                  <div className="flex items-center justify-between text-xs font-mono">
                    <span className="text-[#A1A1AA]">Single Order Limit:</span>
                    <span className="text-blade-primary-accent">₹{formatINR(singleLimit)}</span>
                  </div>
                </div>
              </div>

              <Link
                href="/checkout"
                className="w-full py-3 px-4 rounded-md bg-[#1E1E1E] hover:bg-[#262626] border border-[#27272A] hover:border-[#0052FF] text-blade-primary-accent font-mono text-xs font-semibold flex items-center justify-center gap-2 transition-all cursor-pointer"
              >
                <span>Launch Live Scenario &rarr;</span>
                <ArrowRight className="w-3.5 h-3.5 transition-transform group-hover:translate-x-1" />
              </Link>
            </div>

            {/* Stage 4: Policy-Grounded Returns & Refunds */}
            <div className="p-4 sm:p-5 rounded-lg bg-[#141414] border border-[#27272A] hover:border-[#0052FF] transition-all flex flex-col justify-between space-y-4 relative overflow-hidden group">
              <div className="space-y-4">
                <div className="flex items-center justify-between">
                  <span className="text-[10px] font-mono text-white bg-[#D97706] px-2.5 py-1 rounded font-bold">
                    STAGE 04 &bull; RESOLUTION
                  </span>
                  <span className="text-[11px] font-mono text-[#A1A1AA]">Returns &amp; Refunds</span>
                </div>
                <div>
                  <h3 className="text-lg font-bold text-[#FAFAFA] flex items-center gap-2">
                    <ShieldCheck className="w-5 h-5 text-amber-400" />
                    Policy-Grounded Returns &amp; Refunds
                  </h3>
                  <p className="text-xs text-[#A1A1AA] mt-2 leading-relaxed">
                    Submit return or refund requests with instant policy adjudication. Perishable dairy claims get fast-tracked, while electronics and apparel follow clear warranty schedules.
                  </p>
                </div>
                <div className="space-y-2 pt-2 border-t border-[#27272A]">
                  <div className="flex items-center justify-between text-xs font-mono">
                    <span className="text-[#A1A1AA]">Target Scenario:</span>
                    <span className="text-[#FAFAFA]">Order Dispute &amp; Policy Adjudication</span>
                  </div>
                  <div className="flex items-center justify-between text-xs font-mono">
                    <span className="text-[#A1A1AA]">Store Credit Parity:</span>
                    <span className="text-[#059669]">100% Face Value (0% Fee)</span>
                  </div>
                  <div className="flex items-center justify-between text-xs font-mono">
                    <span className="text-[#A1A1AA]">Dairy Window:</span>
                    <span className="text-[#FAFAFA]">Deterministic 24h Expiry</span>
                  </div>
                </div>
              </div>

              <Link
                href="/resolution"
                className="w-full py-3 px-4 rounded-md bg-[#1E1E1E] hover:bg-[#262626] border border-[#27272A] hover:border-[#0052FF] text-blade-primary-accent font-mono text-xs font-semibold flex items-center justify-center gap-2 transition-all cursor-pointer"
              >
                <span>Launch Live Scenario &rarr;</span>
                <ArrowRight className="w-3.5 h-3.5 transition-transform group-hover:translate-x-1" />
              </Link>
            </div>
          </div>
        </div>
      </AnimatedSection>

      {/* ─── Section 3: Live Verification Telemetry ─── */}
      <AnimatedSection className="relative z-10 min-h-[50vh] flex items-center px-4 sm:px-6 py-16">
        <div className="max-w-4xl mx-auto space-y-8 w-full text-center">
          <span className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full bg-[#141414] text-blade-primary-accent text-[10px] font-mono font-semibold uppercase tracking-widest border border-[#27272A]">
            <CheckCircle2 className="w-3 h-3 text-[#059669]" />
            Statutory Compliance &amp; Verification
          </span>
          <h2 className="text-2xl sm:text-3xl font-bold text-[#FAFAFA]">
            Production Architectural Standards
          </h2>
          <div className="grid grid-cols-2 sm:grid-cols-4 gap-4">
            {[
              { label: 'Unique Real SKUs', value: totalCountDisplay, sub: 'Zero Title Clones' },
              { label: 'Statutory GST Slabs', value: '6 Categories', sub: 'HSN 8471/8517/6203' },
              { label: 'Sub-Agent Swarm', value: '6 Agents', sub: 'ReAct Orchestration' },
              { label: 'Vector Similarity', value: '384-Dim', sub: 'Pinecone / pgvector' },
            ].map(({ label, value, sub }) => (
              <div key={label} className="p-4 rounded-md bg-[#141414] border border-[#27272A] text-center">
                <div className="text-blade-primary-accent font-bold font-mono text-lg">{value}</div>
                <div className="text-[11px] font-semibold text-[#FAFAFA] mt-1">{label}</div>
                <div className="text-[10px] text-[#A1A1AA] font-mono mt-0.5">{sub}</div>
              </div>
            ))}
          </div>
        </div>
      </AnimatedSection>

      {/* ─── Section 4: Storefront CTA ─── */}
      <AnimatedSection className="relative z-10 min-h-[40vh] flex items-center justify-center px-4 sm:px-6 py-16">
        <div className="text-center space-y-6 max-w-lg p-8 sm:p-10 rounded-xl bg-[#141414] border border-[#27272A] relative overflow-hidden">
          <div className="relative z-10 space-y-4">
            <div className="inline-flex items-center gap-2 px-3 py-1 rounded-full bg-[#0A0A0A] text-blade-primary-accent text-[10px] font-mono font-semibold uppercase tracking-widest border border-[#27272A]">
              <ShoppingBag className="w-3 h-3" /> Ready to Experience Agentic Commerce
            </div>
            <h2 className="text-2xl sm:text-3xl font-bold text-[#FAFAFA]">
              Launch the <span className="text-blade-primary-accent">Shopping Assistant</span>
            </h2>
            <p className="text-xs sm:text-sm text-[#A1A1AA] leading-relaxed">
              Query the {totalCountDisplay}-SKU catalog, inspect real-time knowledge graphs, negotiate prices, and try checkout.
            </p>
            <div className="pt-2">
              <Link href="/">
                <MagneticButton
                  variant="primary"
                  size="lg"
                  icon={<ArrowRight className="w-4 h-4" />}
                  className="mx-auto"
                >
                  Open Shopping Assistant
                </MagneticButton>
              </Link>
            </div>
          </div>
        </div>
      </AnimatedSection>
    </div>
  );
};
