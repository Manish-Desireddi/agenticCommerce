import React from 'react';
import { ShieldAlert, RotateCcw, Sliders, Receipt } from 'lucide-react';

export default function ResolutionLoading() {
  return (
    <div className="min-h-dvh bg-blade-base text-blade-high-contrast flex flex-col font-sans">
      <main className="flex-1 w-full max-w-[94vw] 2xl:max-w-[1680px] mx-auto p-4 sm:p-8 space-y-6">
        {/* Top Header Banner Skeleton */}
        <div className="bg-blade-surface border border-blade-border p-6 sm:p-8 rounded-xl flex flex-col md:flex-row md:items-center justify-between gap-4">
          <div className="space-y-2">
            <div className="inline-flex items-center gap-2 px-2.5 py-0.5 rounded bg-blade-interactive-surface border border-blade-border text-xs font-mono text-blade-primary-accent">
              <ShieldAlert className="w-3.5 h-3.5" />
              <span>Customer Care &amp; Returns</span>
            </div>
            <h1 className="text-2xl sm:text-3xl font-black text-blade-high-contrast tracking-tight font-sans">
              Order Resolution Desk
            </h1>
            <div className="skeleton-shimmer h-3 w-full max-w-sm rounded-blade-sm" />
          </div>

          <div className="flex items-center gap-2 bg-blade-interactive-surface border border-blade-border p-3 rounded-lg text-xs font-mono">
            <span className="w-2.5 h-2.5 rounded-full bg-emerald-500 animate-pulse" />
            <span className="text-blade-muted">Return Guarantee:</span>
            <div className="skeleton-shimmer h-3 w-20 rounded-blade-sm" />
          </div>
        </div>

        {/* Main 2-Column Grid */}
        <div className="grid grid-cols-1 lg:grid-cols-12 gap-6">
          {/* Left Column: Claim Submission & Triage (5 Columns) */}
          <div className="lg:col-span-5 space-y-4">
            <div className="bg-blade-surface border border-blade-border p-6 rounded-xl space-y-5">
              <div className="flex items-center justify-between border-b border-blade-border pb-3">
                <h2 className="text-sm font-bold text-blade-high-contrast flex items-center gap-2">
                  <RotateCcw className="w-4 h-4 text-blade-primary-accent" /> Claim Submission
                </h2>
                <span className="text-[10px] font-mono text-blade-muted">Step 1: Evaluation</span>
              </div>

              {/* Purchased Orders Select Skeleton */}
              <div className="space-y-1.5">
                <label className="text-xs font-bold text-blade-muted block font-mono">
                  Select Order for Return or Warranty:
                </label>
                <div className="skeleton-shimmer h-9 w-full rounded-[5px]" />
              </div>

              {/* Order ID & Item SKU Skeletons */}
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                <div className="space-y-1">
                  <label className="text-xs font-semibold text-blade-high-contrast">Order ID</label>
                  <div className="skeleton-shimmer h-8 w-full rounded-[5px]" />
                </div>
                <div className="space-y-1">
                  <label className="text-xs font-semibold text-blade-high-contrast">Item Ref</label>
                  <div className="skeleton-shimmer h-8 w-full rounded-[5px]" />
                </div>
              </div>

              {/* Delivery Age Badge Skeleton */}
              <div className="p-3 rounded-lg border border-blade-border bg-blade-interactive-surface flex items-center justify-between text-xs">
                <span className="font-semibold text-blade-high-contrast">Delivery Status &amp; Age:</span>
                <div className="skeleton-shimmer h-5 w-full max-w-xs rounded" />
              </div>

              {/* Condition Checkbox Skeleton */}
              <div className="flex items-center gap-2">
                <div className="skeleton-shimmer h-4 w-4 rounded shrink-0" />
                <div className="skeleton-shimmer h-3 w-4/5 rounded-blade-sm" />
              </div>

              {/* Customer Issue Textarea Skeleton */}
              <div className="space-y-1">
                <label className="text-xs font-semibold text-blade-high-contrast">Issue Description</label>
                <div className="skeleton-shimmer h-20 w-full rounded-[5px]" />
              </div>

              {/* Submit CTA Skeleton */}
              <div className="skeleton-shimmer h-10 w-full rounded-[5px]" />
            </div>
          </div>

          {/* Right Column: Policy Assessment & Triage Skeleton (7 Columns - Equalized Height) */}
          <div className="lg:col-span-7 space-y-4">
            <div className="bg-blade-surface border border-blade-border p-8 rounded-xl text-center flex flex-col items-center justify-center space-y-3 h-full min-h-[520px]">
              <div className="w-12 h-12 rounded-xl bg-blade-interactive-surface border border-blade-border flex items-center justify-center text-blade-muted">
                <Sliders className="w-6 h-6 text-blade-primary-accent" />
              </div>
              <div className="skeleton-shimmer h-4 w-full max-w-xs rounded-blade-sm" />
              <div className="skeleton-shimmer h-3 w-full max-w-sm rounded-blade-sm" />
            </div>
          </div>
        </div>

        {/* Bottom Section: Resolution Ledger Skeleton */}
        <div className="bg-blade-surface border border-blade-border p-6 rounded-xl space-y-4 w-full min-w-0">
          <div className="flex items-center justify-between border-b border-blade-border pb-3">
            <div className="flex items-center gap-2">
              <Receipt className="w-4 h-4 text-blade-primary-accent" />
              <h2 className="text-xs font-bold text-blade-high-contrast uppercase tracking-wider font-mono">
                Resolution Ledger
              </h2>
            </div>
            <div className="skeleton-shimmer h-3 w-16 rounded" />
          </div>

          <div className="space-y-2">
            <div className="skeleton-shimmer h-8 w-full rounded-[4px]" />
            <div className="skeleton-shimmer h-8 w-full rounded-[4px]" />
            <div className="skeleton-shimmer h-8 w-full rounded-[4px]" />
          </div>
        </div>
      </main>
    </div>
  );
}
