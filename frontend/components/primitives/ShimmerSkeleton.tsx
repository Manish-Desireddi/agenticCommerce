'use client';

import React from 'react';

type SkeletonVariant = 'card' | 'text' | 'chart' | 'graph' | 'avatar' | 'button';

interface ShimmerSkeletonProps {
  variant?: SkeletonVariant;
  lines?: number;
  className?: string;
}

const VARIANT_STYLES: Record<SkeletonVariant, string> = {
  card: 'h-48 w-full rounded-blade-lg',
  text: 'h-4 w-full rounded-blade-sm',
  chart: 'h-64 w-full rounded-blade-lg',
  graph: 'h-80 w-full rounded-blade-lg',
  avatar: 'h-8 w-8 rounded-full',
  button: 'h-9 w-24 rounded-blade',
};

const LINE_WIDTHS = ['85%', '72%', '90%', '65%'];

export const ShimmerSkeleton: React.FC<ShimmerSkeletonProps> = ({
  variant = 'text',
  lines = 1,
  className = '',
}) => {
  if (variant === 'card') {
    return (
      <div className={`blade-card p-5 space-y-3 ${className}`} style={{ pointerEvents: 'none' }}>
        <div className="flex items-center gap-3">
          <div className="skeleton-shimmer h-8 w-8 rounded-full shrink-0" />
          <div className="flex-1 space-y-2">
            <div className="skeleton-shimmer h-4 w-2/3 rounded-blade-sm" />
            <div className="skeleton-shimmer h-3 w-1/3 rounded-blade-sm" />
          </div>
        </div>
        <div className="skeleton-shimmer h-24 w-full rounded-blade" />
        <div className="flex gap-2">
          <div className="skeleton-shimmer h-8 w-20 rounded-blade" />
          <div className="skeleton-shimmer h-8 w-20 rounded-blade" />
        </div>
      </div>
    );
  }

  if (variant === 'chart') {
    return (
      <div className={`blade-card p-5 space-y-3 ${className}`} style={{ pointerEvents: 'none' }}>
        <div className="flex items-center justify-between">
          <div className="skeleton-shimmer h-4 w-32 rounded-blade-sm" />
          <div className="flex gap-2">
            <div className="skeleton-shimmer h-6 w-16 rounded-blade" />
            <div className="skeleton-shimmer h-6 w-16 rounded-blade" />
          </div>
        </div>
        <div className="skeleton-shimmer h-52 w-full rounded-blade" />
      </div>
    );
  }

  if (variant === 'graph') {
    return (
      <div className={`blade-card p-5 space-y-3 ${className}`} style={{ pointerEvents: 'none' }}>
        <div className="skeleton-shimmer h-4 w-40 rounded-blade-sm" />
        <div className="relative h-72 w-full rounded-blade overflow-hidden">
          <div className="skeleton-shimmer absolute inset-0" />
          <div className="absolute top-8 left-12 skeleton-shimmer h-10 w-10 rounded-full" />
          <div className="absolute top-20 right-16 skeleton-shimmer h-10 w-10 rounded-full" />
          <div className="absolute bottom-12 left-1/3 skeleton-shimmer h-10 w-10 rounded-full" />
          <div className="absolute bottom-8 right-1/4 skeleton-shimmer h-10 w-10 rounded-full" />
        </div>
      </div>
    );
  }

  return (
    <div className={`space-y-2 ${className}`} style={{ pointerEvents: 'none' }}>
      {Array.from({ length: lines }).map((_, i) => (
        <div
          key={i}
          className={`skeleton-shimmer ${VARIANT_STYLES[variant]}`}
          style={
            variant === 'text' && i === lines - 1
              ? { width: LINE_WIDTHS[i % LINE_WIDTHS.length] }
              : undefined
          }
        />
      ))}
    </div>
  );
};

