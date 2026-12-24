'use client';

import React, { useState, useEffect, useRef } from 'react';
import { motion, AnimatePresence } from 'framer-motion';
import {
  Play,
  Pause,
  RotateCcw,
  Network,
  ShoppingBag,
  Scale,
  ShieldCheck,
  CheckCircle2,
  MousePointer,
  ArrowRight,
  Package,
  Layers,
  Percent,
  Clock,
  FileText
} from 'lucide-react';
import Link from 'next/link';

interface WalkthroughStage {
  id: number;
  badge: string;
  title: string;
  route: string;
  ctaLabel: string;
  typedText: string;
  buttonLabel: string;
  resultTitle: string;
  resultSubtitle: string;
  metrics: { label: string; value: string; accent?: string }[];
}

const STAGES: WalkthroughStage[] = [
  {
    id: 0,
    badge: '01 • SHOPPING ASSISTANT',
    title: 'Find products and bundles',
    route: '/?q=Wrogn%20slim%20denim%20and%20combos',
    ctaLabel: 'Launch Assistant',
    typedText: 'Show Wrogn slim fit denim and matching overshirt under ₹5,000',
    buttonLabel: 'Query',
    resultTitle: 'Wrogn Slim Tapered Stretch Denim + Tartan Overshirt Combo',
    resultSubtitle: '6 in-stock items matched, plus related bundles',
    metrics: [
      { label: 'Primary Match', value: '₹2,999.00', accent: 'text-[#0052FF]' },
      { label: 'Combo Bundle', value: '₹4,898.00', accent: 'text-[#FAFAFA]' },
      { label: 'Tax', value: '12% GST' },
    ],
  },
  {
    id: 1,
    badge: '02 • PRICE NEGOTIATOR',
    title: 'Bulk Price Negotiation',
    route: '/products?category=Wearables',
    ctaLabel: 'Try Live Bargaining',
    typedText: 'Startup team bulk order: 10 units @ ₹2,100/unit target budget',
    buttonLabel: 'Submit Offer (₹21,000)',
    resultTitle: 'Example counter-offer: ₹2,150 per unit (14% off for 10 units)',
    resultSubtitle: 'Also offered: buy more for a better rate, pay in 3 parts, or pick an item within budget',
    metrics: [
      { label: 'List price (10 units)', value: '₹24,990.00' },
      { label: 'Agreed price', value: '₹21,500.00', accent: 'text-[#FAFAFA]' },
      { label: '3-part payment', value: '₹7,166.67 today', accent: 'text-[#0052FF]' },
    ],
  },
  {
    id: 2,
    badge: '03 • SPLIT PAYMENT',
    title: '3-Part Split Checkout',
    route: '/checkout',
    ctaLabel: 'Open Checkout Flow',
    typedText: 'Pay part 1 of 3 (₹7,166.67) at your locked price',
    buttonLabel: 'Pay part 1 now',
    resultTitle: 'Order confirmed, part 1 paid (partly paid)',
    resultSubtitle: 'Receipt issued • Tax invoice ready (CGST 9% + SGST 9%)',
    metrics: [
      { label: 'Part 1 paid', value: '₹7,166.67', accent: 'text-[#FAFAFA]' },
      { label: 'Parts 2 and 3', value: 'Day 15 and day 30' },
      { label: 'Checked in', value: '1.2 seconds', accent: 'text-[#0052FF]' },
    ],
  },
  {
    id: 3,
    badge: '04 • RETURNS AGENT',
    title: 'Instant claim decision',
    route: '/resolution',
    ctaLabel: 'Test Resolution Desk',
    typedText: 'Milk bottle seal leaked and arrived sour on delivery (12h elapsed)',
    buttonLabel: 'Check my claim',
    resultTitle: 'Approved: full refund of ₹120.00, no return needed',
    resultSubtitle: 'Claims on fresh food after 24 hours, or that do not match the order, are declined (₹0)',
    metrics: [
      { label: 'Claim at 12 hours', value: '100% Refund', accent: 'text-[#FAFAFA]' },
      { label: 'Claim on day 5', value: 'Declined (₹0)', accent: 'text-[#DC2626]' },
      { label: 'Store credit option', value: 'Full value', accent: 'text-[#0052FF]' },
    ],
  },
];

function MiniSearchFeedPreview() {
  return (
    <div className="space-y-3">
      <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
        {/* Product Card */}
        <div className="p-3 rounded-lg bg-[#1E1E1E] border border-[#27272A] flex items-center justify-between gap-3">
          <div className="space-y-1 min-w-0">
            <div className="flex items-center gap-1.5">
              <span className="text-[10px] font-mono text-white bg-[#0052FF] border border-transparent px-2 py-0.5 rounded font-bold">
                94.2% Match
              </span>
              <span className="text-[10px] font-mono text-white bg-[#059669] border border-transparent px-2 py-0.5 rounded font-bold">
                18 in stock
              </span>
            </div>
            <div className="text-xs font-bold text-[#FAFAFA] truncate">Wrogn Slim Tapered Stretch Denim</div>
            <div className="text-xs font-mono font-bold text-[#0052FF] tabular-nums">₹2,999.00</div>
          </div>
          <div className="w-10 h-10 rounded bg-[#141414] border border-[#27272A] flex items-center justify-center shrink-0">
            <ShoppingBag className="w-4 h-4 text-[#A1A1AA]" />
          </div>
        </div>

        {/* Combo Bundle Card */}
        <div className="p-3 rounded-lg bg-[#1E1E1E] border border-[#0052FF] flex items-center justify-between gap-3">
          <div className="space-y-1 min-w-0">
            <span className="text-[10px] font-mono text-white bg-[#0035A8] border border-transparent px-2 py-0.5 rounded font-bold">
              Frequently Bought Together
            </span>
            <div className="text-xs font-bold text-[#FAFAFA] truncate">+ Tartan Overshirt Combo</div>
            <div className="flex items-center gap-2 text-xs font-mono tabular-nums">
              <span className="font-bold text-[#FAFAFA]">₹4,898.00</span>
              <span className="text-[10px] line-through text-[#71717A]">₹5,697.00</span>
              <span className="text-[10px] text-white font-bold bg-[#059669] px-1.5 py-0.5 rounded font-mono text-2xs">Save ₹799</span>
            </div>
          </div>
          <span className="text-[10px] font-semibold text-white bg-[#0052FF] px-2.5 py-1.5 rounded-md shrink-0">
            Add Bundle
          </span>
        </div>
      </div>
    </div>
  );
}

function MiniNegotiationPreview() {
  return (
    <div className="space-y-2.5">
      <div className="p-3 rounded-lg bg-[#1E1E1E] border border-[#27272A] space-y-2">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="text-xs font-bold text-[#FAFAFA]">
            Target: Noise ColorFit Pro 5 (10 units)
          </div>
          <div className="flex items-center gap-1.5">
            <span className="text-[10px] font-mono text-[#A1A1AA] bg-[#0A0A0A] border border-[#27272A] px-2 py-0.5 rounded tabular-nums">
              MRP ₹24,990
            </span>
            <span className="text-[10px] font-mono text-white bg-[#0052FF] border border-transparent px-2 py-0.5 rounded font-bold tabular-nums">
              3 parts: ₹4,500/mo
            </span>
          </div>
        </div>

        <div className="p-2.5 rounded bg-[#0A0A0A] border border-[#059669] flex items-center justify-between gap-2">
          <div className="space-y-0.5">
            <span className="text-[10px] font-mono text-white bg-[#059669] border border-transparent px-2 py-0.5 rounded font-bold">
              Counter-offer: 14% off for bulk
            </span>
            <div className="text-sm font-bold font-mono text-[#FAFAFA] tabular-nums">
              ₹2,150.00 / unit <span className="text-xs text-[#A1A1AA]">(Total ₹21,500.00)</span>
            </div>
          </div>
          <span className="text-[11px] font-mono text-white font-bold bg-[#059669] px-2.5 py-1 rounded border border-transparent">
            Instant Approval
          </span>
        </div>

        <div className="flex flex-wrap gap-1.5 pt-0.5">
          <span className="text-[10px] font-mono text-white bg-[#0035A8] border border-transparent px-2 py-0.5 rounded font-medium tabular-nums">
            Step-Up: 15u @ ₹1,999/u
          </span>
          <span className="text-[10px] font-mono text-white bg-[#0052FF] border border-transparent px-2 py-0.5 rounded font-medium tabular-nums">
            3 parts: ₹7,166.67 now
          </span>
          <span className="text-[10px] font-mono text-[#A1A1AA] bg-[#141414] border border-[#27272A] px-2 py-0.5 rounded font-medium tabular-nums">
            Alt: boAt Wave Sigma @ ₹1,799
          </span>
        </div>
      </div>
    </div>
  );
}

function MiniSettlementPreview() {
  return (
    <div className="space-y-2.5">
      <div className="p-3 rounded-lg bg-[#1E1E1E] border border-[#27272A] space-y-2.5">
        <div className="flex items-center justify-between text-xs">
          <span className="font-bold text-[#FAFAFA]">3-part payment schedule</span>
          <span className="font-mono text-[10px] text-white bg-[#059669] border border-transparent px-2 py-0.5 rounded font-bold">
            Signed and secure
          </span>
        </div>

        <div className="grid grid-cols-1 sm:grid-cols-3 gap-2">
          <div className="p-2 rounded bg-[#0A0A0A] border border-[#059669] space-y-1">
            <div className="flex items-center justify-between">
              <span className="text-[10px] font-mono font-bold text-white bg-[#059669] px-1.5 py-0.2 rounded">
                Part 1
              </span>
              <span className="text-[10px] text-[#FAFAFA] font-bold">PAID NOW</span>
            </div>
            <div className="text-xs font-mono font-bold text-white tabular-nums">₹7,166.67</div>
            <div className="text-[10px] text-[#71717A] font-mono">Paid today</div>
          </div>

          <div className="p-2 rounded bg-[#0A0A0A] border border-[#2563EB] space-y-1">
            <div className="flex items-center justify-between">
              <span className="text-[10px] font-mono font-bold text-white bg-[#0035A8] px-1.5 py-0.2 rounded">
                Part 2
              </span>
              <span className="text-[10px] text-[#FAFAFA] font-bold">Day 15</span>
            </div>
            <div className="text-xs font-mono font-bold text-white tabular-nums">₹7,166.67</div>
            <div className="text-[10px] text-[#71717A] font-mono">Charged on delivery</div>
          </div>

          <div className="p-2 rounded bg-[#0A0A0A] border border-[#27272A] space-y-1">
            <div className="flex items-center justify-between">
              <span className="text-[10px] font-mono font-bold text-[#A1A1AA] bg-[#141414] px-1.5 py-0.2 rounded">
                Part 3
              </span>
              <span className="text-[10px] text-[#71717A] font-bold">Day 30</span>
            </div>
            <div className="text-xs font-mono font-bold text-white tabular-nums">₹7,166.67</div>
            <div className="text-[10px] text-[#71717A] font-mono">Checked after delivery</div>
          </div>
        </div>

        <div className="flex items-center justify-between text-[11px] font-mono text-[#A1A1AA] pt-1 border-t border-[#27272A]">
          <span>GST: 18% (CGST 9% + SGST 9%)</span>
          <span className="text-[#FAFAFA] font-bold tabular-nums">₹0.00 Platform Fee</span>
        </div>
      </div>
    </div>
  );
}

function MiniResolutionPreview() {
  return (
    <div className="space-y-2.5">
      <div className="p-3 rounded-lg bg-[#1E1E1E] border border-[#27272A] space-y-2">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="text-xs font-bold text-[#FAFAFA]">
            ORD-20261112-9A4B1C &bull; Country Delight A2 Cow Milk 1L
          </div>
          <span className="text-[10px] font-mono text-white bg-[#059669] border border-transparent px-2 py-0.5 rounded font-bold">
            100% Instant Refund
          </span>
        </div>

        {/* Delivery timeline bar */}
        <div className="space-y-1">
          <div className="flex justify-between text-[10px] font-mono text-[#A1A1AA]">
            <span>Delivered 12 hours ago (within the 24-hour window)</span>
            <span className="text-white bg-[#059669] px-1.5 py-0.5 rounded font-bold text-2xs">Within the window</span>
          </div>
          <div className="w-full bg-[#0A0A0A] h-2 rounded-full overflow-hidden flex border border-[#27272A]">
            <div className="bg-[#059669] h-full w-1/2" />
            <div className="bg-[#27272A] h-full w-1/2" />
          </div>
        </div>

        <div className="p-2.5 rounded bg-[#0A0A0A] border border-[#059669] flex items-center justify-between gap-2">
          <div className="space-y-0.5">
            <div className="text-xs font-bold text-[#FAFAFA]">
              Outcome: full refund of ₹120.00
            </div>
            <div className="text-[10px] font-mono text-[#A1A1AA]">
              Fresh food claim approved &bull; no return needed
            </div>
          </div>
          <span className="text-[10px] font-mono text-white bg-[#0052FF] border border-transparent px-2 py-0.5 rounded font-bold shrink-0">
            ₹0.00 Return Fee
          </span>
        </div>
      </div>
    </div>
  );
}

export const InteractiveWalkthroughPlayer: React.FC = () => {
  const [activeStage, setActiveStage] = useState(0);
  const [isPlaying, setIsPlaying] = useState(true);
  const [charCount, setCharCount] = useState(0);
  const [phase, setPhase] = useState<'typing' | 'clicking' | 'result'>('typing');
  const viewportRef = useRef<HTMLDivElement>(null);
  const submitButtonRef = useRef<HTMLDivElement>(null);
  const [cursorPos, setCursorPos] = useState<{ x: number; y: number }>({ x: 200, y: 55 });

  const current = STAGES[activeStage];

  useEffect(() => {
    setCharCount(0);
    setPhase('typing');
  }, [activeStage]);

  useEffect(() => {
    if (phase === 'clicking' && submitButtonRef.current && viewportRef.current) {
      const btnRect = submitButtonRef.current.getBoundingClientRect();
      const vpRect = viewportRef.current.getBoundingClientRect();
      setCursorPos({
        x: Math.round(btnRect.left - vpRect.left + btnRect.width / 2),
        y: Math.round(btnRect.top - vpRect.top + btnRect.height / 2),
      });
    }
  }, [phase, activeStage]);

  useEffect(() => {
    if (!isPlaying) return;

    if (phase === 'typing') {
      if (charCount < current.typedText.length) {
        const timer = setTimeout(() => setCharCount((c) => c + 2), 28);
        return () => clearTimeout(timer);
      } else {
        const timer = setTimeout(() => setPhase('clicking'), 400);
        return () => clearTimeout(timer);
      }
    }

    if (phase === 'clicking') {
      const timer = setTimeout(() => setPhase('result'), 650);
      return () => clearTimeout(timer);
    }

    if (phase === 'result') {
      const timer = setTimeout(() => {
        setActiveStage((prev) => (prev + 1) % STAGES.length);
      }, 4200);
      return () => clearTimeout(timer);
    }
  }, [isPlaying, phase, charCount, current.typedText.length]);

  return (
    <div className="min-h-[460px] h-auto flex flex-col bg-[#141414] border border-[#27272A] rounded-xl overflow-hidden">
      {/* Top Player Control Bar */}
      <div className="px-3 sm:px-6 py-2.5 bg-[#1E1E1E] border-b border-[#27272A] flex flex-wrap items-center justify-between gap-2.5 shrink-0">
        <div className="flex items-center gap-2">
          <span className="w-2 h-2 rounded-full bg-[#059669] animate-pulse" />
          <span className="text-[11px] sm:text-xs font-mono uppercase tracking-wider text-[#FAFAFA] font-semibold truncate">
            Guided tour • plays through each step for you
          </span>
        </div>
        <div className="flex items-center gap-2 shrink-0">
          <button
            type="button"
            onClick={() => setIsPlaying((p) => !p)}
            className="h-8 px-3 rounded-md bg-[#141414] border border-[#27272A] text-xs font-medium text-[#FAFAFA] hover:border-[#0052FF] inline-flex items-center gap-1.5 transition-colors cursor-pointer focus:outline-none focus-visible:ring-2 focus-visible:ring-[#0052FF]"
          >
            {isPlaying ? <Pause className="w-3.5 h-3.5" /> : <Play className="w-3.5 h-3.5" />}
            {isPlaying ? 'Pause' : 'Play'}
          </button>
          <button
            type="button"
            onClick={() => {
              setCharCount(0);
              setPhase('typing');
              setIsPlaying(true);
            }}
            className="h-8 px-2.5 rounded-md bg-[#141414] border border-[#27272A] text-xs text-[#71717A] hover:text-[#FAFAFA] transition-colors cursor-pointer focus:outline-none focus-visible:ring-2 focus-visible:ring-[#0052FF]"
            title="Replay Stage"
          >
            <RotateCcw className="w-3.5 h-3.5" />
          </button>
        </div>
      </div>

      {/* Stage Selector Tabs */}
      <div className="grid grid-cols-2 lg:grid-cols-4 border-b border-[#27272A] bg-[#0A0A0A] shrink-0">
        {STAGES.map((st, idx) => {
          const isActive = idx === activeStage;
          return (
            <button
              key={st.id}
              type="button"
              onClick={() => {
                setActiveStage(idx);
                setIsPlaying(true);
              }}
              className={`px-3 sm:px-4 py-2.5 text-left border-b-2 transition-colors cursor-pointer focus:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-[#0052FF] ${
                isActive
                  ? 'border-[#0052FF] bg-[#1E1E1E] text-[#FAFAFA]'
                  : 'border-transparent text-[#71717A] hover:text-[#FAFAFA] hover:bg-[#1E1E1E]'
              }`}
            >
              <div className="text-[10px] font-mono uppercase tracking-wider text-[#0052FF]">
                {st.badge}
              </div>
              <div className="text-xs font-semibold truncate mt-0.5">{st.title}</div>
            </button>
          );
        })}
      </div>

      {/* Simulated Interactive Viewport */}
      <div ref={viewportRef} className="relative p-4 sm:p-5 bg-[#0A0A0A] flex-1 flex flex-col justify-between gap-4 overflow-visible">
        {/* Simulated Input & Click Target */}
        <div className="space-y-2.5">
          <div className="flex items-center justify-between text-xs text-[#71717A]">
            <span className="font-mono uppercase">{current.badge} REPLAY, EXAMPLE NUMBERS</span>
            <span className="font-mono text-[11px] text-[#0052FF]">
              {phase === 'typing'
                ? 'Step 1 of 3: typing the request...'
                : phase === 'clicking'
                  ? 'Step 2 of 3: pressing the button...'
                  : 'Step 3 of 3: result'}
            </span>
          </div>

          <div className="p-2.5 sm:p-3 rounded-lg bg-[#1E1E1E] border border-[#27272A] flex flex-col sm:flex-row items-stretch sm:items-center justify-between gap-3">
            <div className="font-mono text-xs text-[#FAFAFA] min-h-[20px] flex items-center">
              <span>{current.typedText.slice(0, charCount)}</span>
              {phase === 'typing' && (
                <span className="inline-block w-1.5 h-4 bg-[#0052FF] ml-1 animate-pulse" />
              )}
            </div>
            <motion.div
              ref={submitButtonRef}
              animate={
                phase === 'clicking'
                  ? { scale: [1, 0.92, 1.04, 1] }
                  : { scale: 1 }
              }
              transition={{ duration: 0.35 }}
              className={`h-8 px-3.5 rounded-md text-xs font-semibold inline-flex items-center justify-center gap-1.5 shrink-0 ${
                phase === 'clicking' || phase === 'result'
                  ? 'bg-[#0052FF] text-white '
                  : 'bg-[#141414] text-[#71717A] border border-[#27272A]'
              }`}
            >
              <Network className="w-3.5 h-3.5" />
              <span>{current.buttonLabel}</span>
            </motion.div>
          </div>
        </div>

        {/* Simulated Realistic Miniature Screen Preview with Zero CLS */}
        <div className="min-h-[190px] h-auto flex flex-col justify-center overflow-visible">
          <AnimatePresence mode="wait">
            {phase === 'result' ? (
              <motion.div
                key={`res-${current.id}`}
                initial={{ opacity: 0, y: 10 }}
                animate={{ opacity: 1, y: 0 }}
                exit={{ opacity: 0, y: -6 }}
                transition={{ duration: 0.2 }}
                className="p-3 sm:p-4 rounded-lg bg-[#141414] border border-[#0052FF] space-y-3"
              >
                <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2">
                  <div>
                    <div className="flex items-center gap-2 text-[#FAFAFA] text-xs font-mono font-semibold">
                      <CheckCircle2 className="w-3.5 h-3.5 text-[#059669]" />
                      <span>DONE</span>
                    </div>
                    <h4 className="text-xs sm:text-sm font-bold text-[#FAFAFA] mt-0.5 truncate">
                      {current.resultTitle}
                    </h4>
                    <p className="text-[11px] text-[#A1A1AA] mt-0.5 truncate">{current.resultSubtitle}</p>
                  </div>
                  <Link
                    href={current.route}
                    className="h-8 px-3 rounded-md bg-[#0052FF] hover:bg-[#0043D1] text-white text-xs font-semibold inline-flex items-center justify-center gap-1.5 shrink-0 transition-colors"
                  >
                    <span>{current.ctaLabel}</span>
                    <ArrowRight className="w-3.5 h-3.5" />
                  </Link>
                </div>

                {/* Realistic Miniature Screen Previews */}
                <div className="pt-0.5">
                  {activeStage === 0 && <MiniSearchFeedPreview />}
                  {activeStage === 1 && <MiniNegotiationPreview />}
                  {activeStage === 2 && <MiniSettlementPreview />}
                  {activeStage === 3 && <MiniResolutionPreview />}
                </div>

                {/* Metrics Pill Grid */}
                <div className="grid grid-cols-1 sm:grid-cols-3 gap-2 pt-2 border-t border-[#27272A]">
                  {current.metrics.map((m) => (
                    <div
                      key={m.label}
                      className="p-2 rounded bg-[#1E1E1E] border border-[#27272A] flex items-center justify-between sm:block"
                    >
                      <div className="text-[9px] font-mono uppercase text-[#A1A1AA]">{m.label}</div>
                      <div className={`text-xs font-mono font-bold mt-0.5 tabular-nums ${m.accent || 'text-[#FAFAFA]'}`}>
                        {m.value}
                      </div>
                    </div>
                  ))}
                </div>
              </motion.div>
            ) : (
              <motion.div
                key={`skel-${current.id}`}
                initial={{ opacity: 0 }}
                animate={{ opacity: 1 }}
                exit={{ opacity: 0 }}
                className="p-4 rounded-lg bg-[#1E1E1E] border border-[#27272A] space-y-2.5"
              >
                <div className="skeleton-shimmer h-4 w-48 rounded" />
                <div className="skeleton-shimmer h-3 w-3/4 rounded" />
                <div className="grid grid-cols-3 gap-2 pt-1">
                  <div className="skeleton-shimmer h-10 rounded" />
                  <div className="skeleton-shimmer h-10 rounded" />
                  <div className="skeleton-shimmer h-10 rounded" />
                </div>
              </motion.div>
            )}
          </AnimatePresence>
        </div>

        {/* Animated Pointer Cursor with Bounding-Box Parity */}
        <motion.div
          animate={
            phase === 'typing'
              ? { left: 160, top: 48, scale: 1, opacity: 0 }
              : phase === 'clicking'
                ? { left: cursorPos.x, top: cursorPos.y, scale: 0.85, opacity: 1 }
                : { left: cursorPos.x + 30, top: cursorPos.y + 70, scale: 1, opacity: 0 }
          }
          transition={{ type: 'spring', stiffness: 140, damping: 20 }}
          className="pointer-events-none absolute z-30 hidden sm:flex items-center gap-1 -ml-3 -mt-3"
        >
          <div className="p-1.5 rounded-full bg-[#0052FF] text-white border border-[#27272A]">
            <MousePointer className="w-3.5 h-3.5" />
          </div>
          {phase === 'clicking' && (
            <span className="px-2 py-0.5 rounded bg-[#0052FF] text-white text-[10px] font-mono font-bold">
              Click!
            </span>
          )}
        </motion.div>
      </div>
    </div>
  );
};
