'use client';

import React from 'react';
import { Cpu } from 'lucide-react';

interface LoadingStateProps {
  type?: 'card-grid' | 'chat-reasoning' | 'audit-shimmer' | 'inline-spinner';
  message?: string;
  stage?: string;
}

export const AgenticCommerceSpinner: React.FC<{ size?: 'sm' | 'md' | 'lg' }> = ({ size = 'md' }) => {
  const sizeClasses = {
    sm: 'w-4 h-4 border-2',
    md: 'w-6 h-6 border-2',
    lg: 'w-10 h-10 border-3'
  };

  return (
    <div className="relative flex items-center justify-center">
      <div
        className={`${sizeClasses[size]} rounded-full border-[#27272A] border-t-[#0052FF] border-r-[#1E1E1E] animate-spin`}
      />
    </div>
  );
};

export const LoadingState: React.FC<LoadingStateProps> = ({
  type = 'card-grid',
  message = 'Finding the best options for you...',
  stage = 'Searching live inventory and finding your best matches...'
}) => {
  if (type === 'inline-spinner') {
    return (
      <div className="flex items-center gap-2.5 text-xs text-[#71717A]">
        <AgenticCommerceSpinner size="sm" />
        <span>{message}</span>
      </div>
    );
  }

  if (type === 'chat-reasoning') {
    return (
      <div className="bg-[#141414] border border-[#27272A] rounded-xl p-5 animate-fade-in flex flex-col gap-3">
        <div className="flex items-center justify-between">
          <div className="flex items-center gap-2.5">
            <AgenticCommerceSpinner size="sm" />
            <span className="text-xs font-bold text-[#FAFAFA] uppercase tracking-wider font-mono">
              {message}
            </span>
          </div>
          <span className="text-[10px] font-mono text-[#0052FF] px-2 py-0.5 rounded bg-[#0052FF] border-transparent text-white font-bold flex items-center gap-1 font-semibold">
            <Cpu className="w-3 h-3 animate-pulse" /> Live Inference
          </span>
        </div>

        <div className="w-full bg-[#1E1E1E] border border-[#27272A] h-1.5 rounded-full overflow-hidden">
          <div className="bg-gradient-to-r from-[#0052FF] via-emerald-400 to-[#0052FF] h-full w-2/3 rounded-full animate-shimmer" />
        </div>

        <p className="text-xs text-[#71717A] font-mono">{stage}</p>
      </div>
    );
  }

  if (type === 'audit-shimmer') {
    return (
      <div className="space-y-2.5">
        {[1, 2, 3].map((i) => (
          <div
            key={i}
            className="p-3.5 rounded-[8px] border border-[#27272A] bg-[#141414] flex flex-col gap-2"
          >
            <div className="flex justify-between items-center">
              <div className="h-3 w-20 rounded bg-[#1E1E1E] skeleton-shimmer" />
              <div className="h-4 w-16 rounded-full bg-[#1E1E1E] skeleton-shimmer" />
            </div>
            <div className="h-3.5 w-full rounded bg-[#1E1E1E] skeleton-shimmer" />
            <div className="h-2.5 w-1/2 rounded bg-[#1E1E1E] skeleton-shimmer" />
          </div>
        ))}
      </div>
    );
  }

  // Default: Skeleton Card Grid
  return (
    <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-4">
      {[1, 2, 3].map((n) => (
        <div
          key={n}
          className="bg-[#141414] border border-[#27272A] rounded-xl p-5 flex flex-col justify-between h-56"
        >
          <div className="space-y-3">
            <div className="flex justify-between items-center">
              <div className="h-4 w-20 rounded-[4px] bg-[#1E1E1E] skeleton-shimmer" />
              <div className="h-3 w-16 rounded bg-[#1E1E1E] skeleton-shimmer" />
            </div>
            <div className="h-5 w-3/4 rounded bg-[#1E1E1E] skeleton-shimmer" />
            <div className="h-3.5 w-full rounded bg-[#1E1E1E] skeleton-shimmer" />
          </div>
          <div className="pt-3 border-t border-[#27272A] flex justify-between items-center">
            <div className="h-4 w-24 rounded bg-[#1E1E1E] skeleton-shimmer" />
            <div className="h-8 w-20 rounded-[6px] bg-[#1E1E1E] skeleton-shimmer" />
          </div>
        </div>
      ))}
    </div>
  );
};
