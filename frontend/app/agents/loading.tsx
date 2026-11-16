import React from 'react';
import { ShimmerSkeleton } from '@/components/primitives/ShimmerSkeleton';

export default function AgentsLoading() {
  return (
    <div className="min-h-screen bg-blade-canvas-bg text-blade-text-primary flex flex-col font-sans">
      <main className="w-full max-w-[94vw] 2xl:max-w-[1680px] mx-auto px-4 sm:px-8 lg:px-12 py-6 space-y-6">
        {/* Banner Skeleton */}
        <div className="bg-[#141414] border border-[#27272A] rounded-xl p-6 flex flex-col md:flex-row items-start md:items-center justify-between gap-4">
          <div className="space-y-2">
            <div className="skeleton-shimmer h-5 w-28 rounded-[4px]" />
            <div className="skeleton-shimmer h-7 w-64 rounded-blade-sm" />
            <div className="skeleton-shimmer h-4 w-96 rounded-blade-sm" />
          </div>
          <div className="skeleton-shimmer h-9 w-28 rounded-[6px]" />
        </div>

        {/* 6 Agent Swarm Cards Grid Skeleton */}
        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-6 gap-4">
          {[1, 2, 3, 4, 5, 6].map((i) => (
            <div key={i} className="bg-[#141414] border border-[#27272A] rounded-xl p-5 space-y-3">
              <div className="skeleton-shimmer h-7 w-7 rounded-lg" />
              <div className="skeleton-shimmer h-4 w-3/4 rounded-blade-sm" />
              <div className="skeleton-shimmer h-3 w-1/2 rounded-blade-sm" />
            </div>
          ))}
        </div>

        {/* Message Bus Skeleton */}
        <div className="bg-[#141414] border border-[#27272A] rounded-xl p-6 space-y-4 min-h-[360px]">
          <div className="skeleton-shimmer h-4 w-40 rounded-blade-sm" />
          <div className="space-y-3">
            {[1, 2, 3, 4].map((i) => (
              <div key={i} className="p-4 rounded-lg bg-[#1E1E1E] border border-[#27272A] flex flex-col md:flex-row gap-4 items-start md:items-center">
                <div className="skeleton-shimmer h-6 w-32 rounded-[4px]" />
                <div className="skeleton-shimmer h-8 flex-1 rounded-[4px]" />
                <div className="skeleton-shimmer h-5 w-20 rounded-[4px]" />
              </div>
            ))}
          </div>
        </div>
      </main>
    </div>
  );
}
