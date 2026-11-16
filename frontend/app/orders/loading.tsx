import React from 'react';
import { ShimmerSkeleton } from '@/components/primitives/ShimmerSkeleton';

export default function OrdersLoading() {
  return (
    <div className="min-h-dvh bg-blade-base text-blade-high-contrast flex flex-col font-sans">
      <main className="w-full max-w-[94vw] 2xl:max-w-[1680px] mx-auto px-4 sm:px-8 lg:px-12 py-6 space-y-6">
        {/* Banner Skeleton */}
        <div className="bg-[#141414] border border-[#27272A] rounded-xl p-6 flex flex-col md:flex-row items-start md:items-center justify-between gap-4">
          <div className="space-y-2">
            <div className="skeleton-shimmer h-5 w-28 rounded-[4px]" />
            <div className="skeleton-shimmer h-7 w-44 rounded-blade-sm" />
            <div className="skeleton-shimmer h-4 w-72 rounded-blade-sm" />
          </div>
          <div className="flex gap-2">
            <div className="skeleton-shimmer h-9 w-24 rounded-[6px]" />
            <div className="skeleton-shimmer h-9 w-32 rounded-[6px]" />
          </div>
        </div>

        {/* 3-Card Stack of Orders Skeleton */}
        <div className="bg-[#141414] border border-[#27272A] rounded-xl p-5 sm:p-6 space-y-4">
          <div className="skeleton-shimmer h-8 w-full rounded-[6px] hidden md:block" />
          <div className="space-y-3">
            {[1, 2, 3].map((i) => (
              <div
                key={i}
                className="p-4 rounded-[6px] border border-[#27272A] bg-[#1E1E1E] flex flex-col md:flex-row items-start md:items-center justify-between gap-4"
              >
                <div className="space-y-2 w-full md:w-1/3">
                  <div className="skeleton-shimmer h-4 w-32 rounded-blade-sm" />
                  <div className="skeleton-shimmer h-3 w-20 rounded-blade-sm" />
                </div>
                <div className="space-y-2 w-full md:w-1/3">
                  <div className="skeleton-shimmer h-4 w-48 rounded-blade-sm" />
                  <div className="skeleton-shimmer h-3 w-24 rounded-blade-sm" />
                </div>
                <div className="flex items-center justify-between md:justify-end gap-3 w-full md:w-1/3">
                  <div className="skeleton-shimmer h-5 w-20 rounded-blade-sm" />
                  <div className="skeleton-shimmer h-8 w-24 rounded-[6px]" />
                </div>
              </div>
            ))}
          </div>
        </div>
      </main>
    </div>
  );
}
