'use client';

import React from 'react';
import { BreadcrumbNav } from '@/components/BreadcrumbNav';
import { PageBanner } from '@/components/PageBanner';
import { Scale, CheckCircle2, AlertOctagon, Terminal } from 'lucide-react';
import { useConfig } from '@/context/ConfigContext';
import { formatINR } from '@/utils/formatters';

export default function TermsPage() {
  const { singleLimitInr, dailyCapInr } = useConfig();
  const singleLimit = singleLimitInr || 250000;
  const dailyCap = dailyCapInr || 500000;

  return (
    <div className="min-h-screen min-h-dvh bg-blade-base text-blade-text-primary font-sans flex flex-col">
      <main className="flex-1 w-full max-w-[94vw] 2xl:max-w-[1680px] mx-auto px-4 sm:px-8 lg:px-12 py-6 sm:py-8 space-y-8">
        <BreadcrumbNav items={[{ label: 'Terms of Service' }]} />

        <PageBanner
          title="Terms of Service & Usage Bounds"
          description="The rules for using the store, spend limits, and how agents act on your behalf."
          badgeText="Legal & Governance"
          BadgeIcon={Scale}
          statsLabel="Single Order Cap"
          statsValue={`₹${formatINR(singleLimit)} INR`}
        />

        <div className="space-y-6">
          <section className="blade-card p-6 sm:p-8 bg-blade-surface border border-blade-border rounded-xl space-y-4">
            <h2 className="text-lg font-bold text-blade-text-primary flex items-center gap-2">
              <CheckCircle2 className="w-5 h-5 text-emerald-400" />
              1. Acceptance and agent authority
            </h2>
            <p className="text-xs sm:text-sm text-blade-text-secondary leading-relaxed">
              By accessing or integrating with the Agentic Commerce API, Workbench, or Merchant Governance Console, you agree that transactions started by agents on your behalf follow the spend limits and refund policies published on this site, and are recorded in an audit log.
            </p>
          </section>

          <section className="blade-card p-6 sm:p-8 bg-blade-surface border border-blade-border rounded-xl space-y-4">
            <h2 className="text-lg font-bold text-blade-text-primary flex items-center gap-2">
              <AlertOctagon className="w-5 h-5 text-amber-400" />
              2. Transaction Gating & Financial Ceilings
            </h2>
            <div className="grid grid-cols-1 sm:grid-cols-3 gap-3 pt-2">
              <div className="p-3.5 rounded-lg border border-blade-border bg-blade-interactive-surface">
                <span className="text-[10px] font-mono uppercase text-blade-text-muted font-bold block">Order Ceiling</span>
                <span className="text-sm font-bold text-blade-text-primary block mt-0.5">₹{formatINR(singleLimit)} INR Max</span>
                <p className="text-[11px] text-blade-text-secondary mt-1 leading-snug">Hard velocity stop. Orders exceeding policy limits require inline step-up HITL clearance.</p>
              </div>
              <div className="p-3.5 rounded-lg border border-blade-border bg-blade-interactive-surface">
                <span className="text-[10px] font-mono uppercase text-blade-text-muted font-bold block">Daily Cumulative</span>
                <span className="text-sm font-bold text-blade-text-primary block mt-0.5">₹{formatINR(dailyCap)} INR Cap</span>
                <p className="text-[11px] text-blade-text-secondary mt-1 leading-snug">System-wide 24-hour aggregate transaction bound.</p>
              </div>
              <div className="p-3.5 rounded-lg border border-blade-border bg-blade-interactive-surface">
                <span className="text-[10px] font-mono uppercase text-blade-text-muted font-bold block">Idempotency</span>
                <span className="text-sm font-bold text-blade-text-primary block mt-0.5">SHA-256 Verified</span>
                <p className="text-[11px] text-blade-text-secondary mt-1 leading-snug">Guaranteed replay attack and double-charge prevention.</p>
              </div>
            </div>
          </section>

          <section className="blade-card p-6 sm:p-8 bg-blade-surface border border-blade-border rounded-xl space-y-4">
            <h2 className="text-lg font-bold text-blade-text-primary flex items-center gap-2">
              <Terminal className="w-5 h-5 text-[#0052FF]" />
              3. API & Cloud Infrastructure Terms
            </h2>
            <p className="text-xs sm:text-sm text-blade-text-secondary leading-relaxed">
              Developers must not attempt to circumvent rate limits, manipulate price multipliers during agent negotiation sessions, or exploit distributed saga compensation rollbacks. All anomalous invocations are logged into the distributed telemetry stream and may lead to automated API credential revocation.
            </p>
          </section>
        </div>
      </main>
    </div>
  );
}
