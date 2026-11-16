import React from 'react';

export function CatalogPageSkeleton({ count = 9 }: { count?: number }) {
  const items = Array.from({ length: count }, (_, idx) => idx + 1);

  return (
    <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-5">
      {items.map((i) => (
        <div
          key={i}
          className="blade-card p-4 sm:p-5 flex flex-col justify-between min-h-[340px] bg-blade-canvas-surface border border-blade-canvas-border rounded-lg"
        >
          <div>
            {/* Top Badges */}
            <div className="flex items-center justify-between gap-2 mb-3">
              <div className="skeleton-shimmer h-5 w-20 rounded" />
              <div className="skeleton-shimmer h-4 w-14 rounded" />
            </div>

            {/* Product Title */}
            <div className="skeleton-shimmer h-5 w-3/4 rounded mb-2" />

            {/* Description */}
            <div className="space-y-1.5 mb-4">
              <div className="skeleton-shimmer h-3.5 w-full rounded" />
              <div className="skeleton-shimmer h-3.5 w-4/5 rounded" />
            </div>

            {/* GST & Logistics Badges */}
            <div className="flex items-center gap-2 mb-4">
              <div className="skeleton-shimmer h-4 w-16 rounded" />
            </div>
          </div>

          {/* Pricing & CTA Actions */}
          <div className="pt-3.5 border-t border-blade-canvas-border">
            <div className="flex items-baseline justify-between mb-3">
              <div className="skeleton-shimmer h-6 w-20 rounded" />
              <div className="skeleton-shimmer h-3.5 w-12 rounded" />
            </div>
            {/* Tier 1: Buy Now Full-Width */}
            <div className="skeleton-shimmer h-9 w-full rounded-md" />
            {/* Tier 2: Add to Cart + Negotiate Equal Grid */}
            <div className="grid grid-cols-2 gap-2 w-full mt-2">
              <div className="skeleton-shimmer h-9 w-full rounded-md" />
              <div className="skeleton-shimmer h-9 w-full rounded-md" />
            </div>
          </div>
        </div>
      ))}
    </div>
  );
}
