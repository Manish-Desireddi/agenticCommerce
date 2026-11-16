import React from 'react';
import { ShimmerSkeleton } from '@/components/primitives/ShimmerSkeleton';

export default function CheckoutLoading() {
  return (
    <div className="min-h-dvh bg-blade-base text-blade-high-contrast flex flex-col font-sans">
      <main className="w-full max-w-[94vw] 2xl:max-w-[1680px] mx-auto px-4 sm:px-8 lg:px-12 py-6 space-y-6">
        {/* Banner Skeleton */}
        <div className="bg-[#141414] border border-[#27272A] rounded-xl p-6 flex flex-col md:flex-row items-start md:items-center justify-between gap-4">
          <div className="space-y-2">
            <div className="skeleton-shimmer h-5 w-32 rounded-[4px]" />
            <div className="skeleton-shimmer h-7 w-56 rounded-blade-sm" />
            <div className="skeleton-shimmer h-4 w-80 rounded-blade-sm" />
          </div>
        </div>

        {/* Checkout Columns Skeleton */}
        <div className="grid grid-cols-1 lg:grid-cols-12 gap-8">
          <div className="lg:col-span-7 bg-[#141414] border border-[#27272A] rounded-xl p-6 space-y-4">
            <div className="skeleton-shimmer h-5 w-48 rounded-blade-sm" />
            <div className="space-y-3">
              {[1, 2, 3].map((i) => (
                <div key={i} className="p-4 rounded-lg bg-[#1E1E1E] border border-[#27272A] flex items-center justify-between">
                  <div className="space-y-2">
                    <div className="skeleton-shimmer h-4 w-40 rounded-blade-sm" />
                    <div className="skeleton-shimmer h-3 w-20 rounded-blade-sm" />
                  </div>
                  <div className="skeleton-shimmer h-5 w-16 rounded-blade-sm" />
                </div>
              ))}
            </div>
          </div>

          <div className="lg:col-span-5 bg-[#141414] border border-[#27272A] rounded-xl p-6 space-y-4">
            <div className="skeleton-shimmer h-5 w-36 rounded-blade-sm" />
            <div className="space-y-2">
              <div className="skeleton-shimmer h-4 w-full rounded-blade-sm" />
              <div className="skeleton-shimmer h-4 w-full rounded-blade-sm" />
              <div className="skeleton-shimmer h-6 w-full rounded-blade-sm pt-2" />
            </div>
            <div className="skeleton-shimmer h-10 w-full rounded-[6px]" />
          </div>
        </div>
      </main>
    </div>
  );
}
