import React from 'react';
import Link from 'next/link';
import { Bot, ArrowLeft, ShoppingBag } from 'lucide-react';
import { AgenticCommerceLogo } from '@/components/AgenticCommerceLogo';

interface NotFoundCardProps {
  title: string;
  message: string;
}

/** Shared body of the site-wide and product 404 pages, so a missing product says what is missing. */
export function NotFoundCard({ title, message }: NotFoundCardProps) {
  return (
    <div className="min-h-[85vh] flex items-center justify-center bg-blade-canvas-bg text-[#FAFAFA] p-4 sm:p-6 font-sans selection:bg-[#0052FF] selection:text-[#0052FF]">
      <div className="blade-card p-8 sm:p-12 max-w-lg w-full text-center bg-[#141414] border border-[#27272A] relative overflow-hidden">
        {/* Brand header */}
        <div className="flex items-center justify-center gap-3 mb-6">
          {/* /logo.svg */}
          <AgenticCommerceLogo className="w-8 h-8" />
          <span className="font-semibold tracking-wide text-[#FAFAFA] text-sm uppercase">AGENTIC COMMERCE</span>
        </div>

        {/* Status Badge */}
        <div className="inline-flex items-center gap-2 px-3 py-1 rounded-full bg-[#DC2626] border border-transparent text-white font-bold font-mono text-xs uppercase tracking-wider mb-6">
          <span className="w-2 h-2 rounded-full bg-[#FFFFFF] animate-pulse" />
          404: not found
        </div>

        <h1 className="text-3xl sm:text-4xl font-extrabold text-[#FAFAFA] tracking-tight mb-3">
          {title}
        </h1>
        <p className="text-sm sm:text-base text-[#71717A] mb-8 max-w-sm mx-auto leading-relaxed">
          {message}
        </p>

        {/* Navigation Action Buttons */}
        <div className="flex flex-col sm:flex-row items-center justify-center gap-3 w-full">
          <Link
            href="/products"
            className="blade-btn-primary w-full sm:w-auto h-11 px-6 rounded-md font-bold text-xs uppercase tracking-wider flex items-center justify-center gap-2 cursor-pointer"
          >
            <ShoppingBag className="w-4 h-4" />
            <span>Browse Product Catalog</span>
          </Link>
          <Link
            href="/agents"
            className="w-full sm:w-auto h-11 px-6 rounded-md font-bold text-xs uppercase tracking-wider bg-[#1E1E1E] hover:bg-[#262626] border border-[#27272A] text-[#FAFAFA] transition-all flex items-center justify-center gap-2 cursor-pointer"
          >
            <Bot className="w-4 h-4 text-[#0052FF]" />
            <span>See the agents at work</span>
          </Link>
        </div>

        {/* Return link */}
        <div className="mt-8 pt-6 border-t border-[#27272A]">
          <Link
            href="/"
            className="inline-flex items-center gap-2 text-xs font-medium text-[#71717A] hover:text-[#0052FF] transition-colors"
          >
            <ArrowLeft className="w-3.5 h-3.5" />
            <span>Back to the store</span>
          </Link>
        </div>
      </div>
    </div>
  );
}
