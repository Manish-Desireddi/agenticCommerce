import React from 'react';

export default function SettingsLoading() {
  return (
    <div className="min-h-dvh bg-blade-base text-blade-high-contrast flex flex-col font-sans">
      <main className="w-full max-w-[94vw] 2xl:max-w-[1680px] mx-auto px-4 sm:px-8 lg:px-12 py-6 space-y-6">
        {/* Breadcrumb Skeleton */}
        <div className="skeleton-shimmer h-4 w-32 rounded-blade-sm" />

        {/* Page Banner Skeleton */}
        <div className="bg-[#141414] border border-[#27272A] rounded-xl p-6 flex flex-col md:flex-row items-start md:items-center justify-between gap-4">
          <div className="space-y-2">
            <div className="skeleton-shimmer h-5 w-36 rounded-[4px]" />
            <div className="skeleton-shimmer h-7 w-60 rounded-blade-sm" />
            <div className="skeleton-shimmer h-4 w-96 max-w-full rounded-blade-sm" />
          </div>
          <div className="flex gap-2">
            <div className="skeleton-shimmer h-9 w-28 rounded-[6px]" />
          </div>
        </div>

        {/* Settings Sections Grid Skeleton */}
        <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
          <div className="lg:col-span-2 space-y-6">
            <div className="bg-[#141414] border border-[#27272A] rounded-xl p-6 space-y-4">
              <div className="skeleton-shimmer h-6 w-48 rounded-[4px]" />
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
                {[1, 2, 3, 4].map((i) => (
                  <div key={i} className="p-4 rounded-xl border border-[#27272A] bg-[#1E1E1E] space-y-3">
                    <div className="skeleton-shimmer h-4 w-3/4 rounded-blade-sm" />
                    <div className="skeleton-shimmer h-3 w-1/2 rounded-blade-sm" />
                    <div className="flex gap-2 pt-2">
                      <div className="skeleton-shimmer h-5 w-20 rounded-full" />
                      <div className="skeleton-shimmer h-5 w-24 rounded-full" />
                    </div>
                  </div>
                ))}
              </div>
            </div>
          </div>
          <div className="space-y-6">
            <div className="bg-[#141414] border border-[#27272A] rounded-xl p-6 space-y-4">
              <div className="skeleton-shimmer h-6 w-40 rounded-[4px]" />
              <div className="skeleton-shimmer h-10 w-full rounded-[6px]" />
              <div className="skeleton-shimmer h-9 w-28 rounded-[6px]" />
            </div>
            <div className="bg-[#141414] border border-[#27272A] rounded-xl p-6 space-y-4">
              <div className="skeleton-shimmer h-6 w-48 rounded-[4px]" />
              <div className="skeleton-shimmer h-4 w-full rounded-blade-sm" />
              <div className="skeleton-shimmer h-4 w-2/3 rounded-blade-sm" />
            </div>
          </div>
        </div>
      </main>
    </div>
  );
}
