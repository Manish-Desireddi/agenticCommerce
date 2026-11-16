import React from 'react';
import { CatalogPageSkeleton } from '@/components/states/CatalogPageSkeleton';

export default function ProductsLoading() {
  return (
    <div className="min-h-dvh bg-blade-base text-blade-high-contrast">
      <main className="w-full max-w-[94vw] 2xl:max-w-[1680px] mx-auto px-4 sm:px-8 lg:px-12 py-6 space-y-6">
        <div className="flex flex-wrap justify-between items-center gap-3">
          <div className="skeleton-shimmer h-8 w-1/3 min-w-[120px] max-w-[200px] rounded-blade-sm" />
          <div className="skeleton-shimmer h-10 w-28 sm:w-32 rounded-[5px]" />
        </div>

        <CatalogPageSkeleton />
      </main>
    </div>
  );
}
