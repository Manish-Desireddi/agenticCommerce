import React from 'react';
import { ShimmerSkeleton } from '@/components/primitives/ShimmerSkeleton';

export default function ProfileLoading() {
  return (
    <div className="w-full max-w-[94vw] 2xl:max-w-[1680px] mx-auto px-4 sm:px-8 lg:px-12 py-6 space-y-6 font-sans">
      {/* Banner Skeleton */}
      <div className="bg-[#141414] border border-[#27272A] rounded-xl p-6 flex flex-col md:flex-row items-start md:items-center justify-between gap-4">
        <div className="space-y-2">
          <div className="skeleton-shimmer h-5 w-32 rounded-[4px]" />
          <div className="skeleton-shimmer h-7 w-64 rounded-blade-sm" />
          <div className="skeleton-shimmer h-4 w-80 rounded-blade-sm" />
        </div>
      </div>

      {/* Grid of Profile Sections */}
      <div className="grid grid-cols-1 md:grid-cols-2 gap-6">
        <div className="bg-[#141414] border border-[#27272A] rounded-xl p-6 space-y-4">
          <div className="skeleton-shimmer h-5 w-36 rounded-blade-sm pb-2 border-b border-[#27272A]" />
          <div className="space-y-3">
            {[1, 2, 3].map((i) => (
              <div key={i} className="space-y-1">
                <div className="skeleton-shimmer h-3 w-24 rounded-blade-sm" />
                <div className="skeleton-shimmer h-10 w-full rounded-[6px]" />
              </div>
            ))}
          </div>
        </div>

        <div className="bg-[#141414] border border-[#27272A] rounded-xl p-6 space-y-4">
          <div className="skeleton-shimmer h-5 w-44 rounded-blade-sm pb-2 border-b border-[#27272A]" />
          <div className="space-y-3">
            {[1, 2, 3].map((i) => (
              <div key={i} className="space-y-1">
                <div className="skeleton-shimmer h-3 w-28 rounded-blade-sm" />
                <div className="skeleton-shimmer h-10 w-full rounded-[6px]" />
              </div>
            ))}
          </div>
        </div>
      </div>
    </div>
  );
}
