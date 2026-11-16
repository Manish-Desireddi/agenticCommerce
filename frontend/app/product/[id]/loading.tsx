import React from 'react';

export default function ProductDetailLoading() {
  return (
    <div className="min-h-dvh bg-blade-base text-blade-high-contrast">
      <main className="w-full max-w-[94vw] 2xl:max-w-[1680px] mx-auto px-4 sm:px-8 lg:px-12 py-8 space-y-6">
        {/* Breadcrumb Skeleton */}
        <div className="flex flex-wrap items-center gap-2">
          <div className="skeleton-shimmer h-4 w-1/4 min-w-[70px] max-w-[110px] rounded-blade-sm" />
          <div className="skeleton-shimmer h-4 w-4 rounded-blade-sm shrink-0" />
          <div className="skeleton-shimmer h-4 w-16 rounded-blade-sm" />
          <div className="skeleton-shimmer h-4 w-4 rounded-blade-sm shrink-0" />
          <div className="skeleton-shimmer h-4 w-1/3 min-w-[90px] max-w-[140px] rounded-blade-sm" />
        </div>

        <div className="grid grid-cols-1 md:grid-cols-12 gap-6 lg:gap-8">
          {/* Main Product Card Skeleton (7 Cols on md/lg) */}
          <div className="md:col-span-7 space-y-6">
            <div className="bg-blade-surface border border-blade-border rounded-xl p-6 sm:p-8 space-y-6">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex flex-wrap items-center gap-2">
                  <div className="skeleton-shimmer h-6 w-20 rounded-[4px]" />
                  <div className="skeleton-shimmer h-6 w-24 rounded-[4px]" />
                </div>
                <div className="skeleton-shimmer h-4 w-24 rounded-[4px]" />
              </div>

              <div className="space-y-3">
                <div className="skeleton-shimmer h-8 w-3/4 rounded-blade-sm" />
                <div className="skeleton-shimmer h-4 w-full rounded-blade-sm" />
                <div className="skeleton-shimmer h-4 w-5/6 rounded-blade-sm" />
              </div>

              <div className="pt-4 border-t border-blade-border flex flex-wrap justify-between items-end gap-3">
                <div className="space-y-2">
                  <div className="skeleton-shimmer h-3 w-1/3 min-w-[80px] rounded-blade-sm" />
                  <div className="skeleton-shimmer h-9 w-1/2 min-w-[120px] rounded-blade-sm" />
                </div>
                <div className="skeleton-shimmer h-7 w-1/3 min-w-[90px] rounded-[4px]" />
              </div>

              <div className="pt-4 flex flex-col sm:flex-row gap-3">
                <div className="skeleton-shimmer h-12 flex-1 rounded-[5px]" />
                <div className="skeleton-shimmer h-12 w-full sm:w-44 rounded-[5px]" />
              </div>
            </div>
          </div>

          {/* Pricing, Live Stock & Purchase / Mandate Actions Skeleton (5 Cols on md/lg) */}
          <div className="md:col-span-5 space-y-6">
            <div className="bg-blade-surface border border-blade-border rounded-xl p-6 sm:p-7 space-y-6">
              <div className="space-y-2">
                <div className="skeleton-shimmer h-3 w-1/3 min-w-[90px] rounded-blade-sm" />
                <div className="skeleton-shimmer h-10 w-1/2 min-w-[120px] rounded-blade-sm" />
              </div>

              <div className="pt-4 border-t border-blade-border">
                <div className="skeleton-shimmer h-8 w-1/2 min-w-[100px] rounded-[4px]" />
              </div>

              <div className="pt-2 space-y-3">
                <div className="skeleton-shimmer h-12 w-full rounded-[6px]" />
                <div className="skeleton-shimmer h-12 w-full rounded-[6px]" />
                <div className="skeleton-shimmer h-10 w-full rounded-[6px]" />
              </div>

              <div className="pt-4 border-t border-blade-border space-y-2">
                <div className="skeleton-shimmer h-3 w-1/2 min-w-[110px] rounded-blade-sm" />
                <div className="skeleton-shimmer h-3 w-2/3 min-w-[130px] rounded-blade-sm" />
              </div>
            </div>
          </div>
        </div>
      </main>
    </div>
  );
}
