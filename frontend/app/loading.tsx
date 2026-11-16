import React from 'react';
import { CatalogPageSkeleton } from '@/components/states/CatalogPageSkeleton';

export default function RootLoading() {
  return (
    <div className="min-h-dvh bg-blade-base text-blade-high-contrast">
      <main className="w-full max-w-[94vw] 2xl:max-w-[1680px] mx-auto px-4 sm:px-8 lg:px-12 py-6 space-y-6">
        {/* Hero Banner Skeleton */}
        <div className="blade-card p-6 sm:p-8 space-y-4">
          <div className="skeleton-shimmer h-6 w-32 rounded-blade-sm" />
          <div className="skeleton-shimmer h-10 w-3/4 rounded-blade-sm" />
          <div className="skeleton-shimmer h-4 w-1/2 rounded-blade-sm" />
          <div className="skeleton-shimmer h-12 w-full rounded-[5px]" />
        </div>

        <CatalogPageSkeleton />
      </main>
    </div>
  );
}
