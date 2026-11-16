import React from 'react';
import { ShimmerSkeleton } from '@/components/primitives/ShimmerSkeleton';

export default function DocsLoading() {
  return (
    <div className="min-h-screen bg-blade-canvas-bg text-blade-text-primary flex flex-col font-sans">
      <main className="w-full max-w-[94vw] 2xl:max-w-[1680px] mx-auto px-4 sm:px-8 lg:px-12 py-6 space-y-6">
        {/* Banner Skeleton */}
        <div className="bg-[#141414] border border-[#27272A] rounded-xl p-6 flex flex-col md:flex-row items-start md:items-center justify-between gap-4">
          <div className="space-y-2">
            <div className="skeleton-shimmer h-5 w-32 rounded-[4px]" />
            <div className="skeleton-shimmer h-7 w-72 rounded-blade-sm" />
            <div className="skeleton-shimmer h-4 w-96 rounded-blade-sm" />
          </div>
          <div className="skeleton-shimmer h-9 w-32 rounded-[6px]" />
        </div>

        {/* Telemetry Status Bar Skeleton */}
        <div className="bg-[#141414] border border-[#27272A] rounded-xl p-6 space-y-4">
          <div className="flex items-center justify-between">
            <div className="skeleton-shimmer h-5 w-64 rounded-blade-sm" />
            <div className="skeleton-shimmer h-6 w-24 rounded-full" />
          </div>
          <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
            {[1, 2, 3, 4].map((i) => (
              <div key={i} className="p-3 rounded-lg bg-[#1E1E1E] border border-[#27272A] space-y-2">
                <div className="skeleton-shimmer h-3 w-16 rounded-blade-sm" />
                <div className="skeleton-shimmer h-6 w-20 rounded-blade-sm" />
              </div>
            ))}
          </div>
        </div>

        {/* Content Section Skeleton */}
        <div className="bg-[#141414] border border-[#27272A] rounded-xl p-6 space-y-4">
          <div className="skeleton-shimmer h-6 w-48 rounded-blade-sm" />
          <div className="skeleton-shimmer h-4 w-full rounded-blade-sm" />
          <div className="skeleton-shimmer h-4 w-5/6 rounded-blade-sm" />
          <div className="skeleton-shimmer h-48 w-full rounded-[6px]" />
        </div>
      </main>
    </div>
  );
}
