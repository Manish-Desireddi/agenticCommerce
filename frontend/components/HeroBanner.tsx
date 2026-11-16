'use client';

import React, { useState, useEffect } from 'react';
import Link from 'next/link';
import { AgenticCommerceLogo } from '@/components/AgenticCommerceLogo';
import { ShieldCheck, CreditCard, Database, ArrowRight, Network } from 'lucide-react';
import { useConfig } from '@/context/ConfigContext';
import { useTelemetry } from '@/hooks/useTelemetry';
import { getApiEndpoint } from '@/utils/apiConfig';

interface HeroBannerProps {
  onQuickPrompt: (query: string) => void;
  totalCatalogCount: number;
  isLoading?: boolean;
}

export const HeroBanner: React.FC<HeroBannerProps> = ({
  onQuickPrompt,
  totalCatalogCount,
  isLoading = false,
}) => {
  const { config, catalogTotalCount } = useConfig();
  const { snapshot } = useTelemetry(true);
  const [skuCount, setSkuCount] = useState<number>(totalCatalogCount || catalogTotalCount || 10032);
  const [isBusy, setIsBusy] = useState<boolean>(isLoading);

  useEffect(() => {
    if (catalogTotalCount > 0) {
      setSkuCount(catalogTotalCount);
    }
  }, [catalogTotalCount]);

  useEffect(() => {
    setIsBusy(isLoading);
  }, [isLoading]);

  useEffect(() => {
    if (typeof window === 'undefined') return;
    const handleLoading = (e: any) => {
      if (typeof e?.detail?.isLoading === 'boolean') {
        setIsBusy(e.detail.isLoading);
      }
    };
    window.addEventListener('agentic:workbench_loading', handleLoading);
    return () => window.removeEventListener('agentic:workbench_loading', handleLoading);
  }, []);

  const effectiveLoading = isLoading || isBusy;

  useEffect(() => {
    let isMounted = true;
    fetch(getApiEndpoint('/commerce/catalog/count'))
      .then(res => res.json())
      .then(data => {
        if (isMounted && (data?.in_stock_sku_count || data?.count)) {
          setSkuCount(Number(data.in_stock_sku_count || data.count));
        }
      })
      .catch(() => { });
    return () => {
      isMounted = false;
    };
  }, []);
  const quickPrompts = [
    { label: 'Wrogn Slim Denim + Combos', query: 'Show Wrogn slim fit denim and frequently bought with items' },
    { label: 'A2 Cow Milk 10-Min Delivery', query: 'A2 cow milk 10 minute delivery' },
    { label: 'boAt ANC Wireless Earbuds', query: 'boAt wireless earbuds ANC fast charging' },
    { label: 'Checkout Under ₹5k', query: 'Checkout under ₹5k for top-rated in-stock product' },
  ];

  return (
    <div className="blade-card p-6 sm:p-8 relative overflow-hidden">
      <div className="relative z-10 flex flex-col gap-6">
        {/* Hero Headline & Subtitle */}
        <div className="max-w-3xl space-y-3">
          <h1 className="text-4xl font-black tracking-tight text-blade-text-primary leading-tight font-sans">
            Agentic Commerce Engine
          </h1>
          <p className="text-xs sm:text-sm text-blade-text-muted leading-relaxed max-w-2xl font-normal">
            Shop {skuCount ? Number(skuCount).toLocaleString('en-IN') : '10,032'} manufacturer-sourced products. Negotiate volume discounts, split a purchase into three payments, and get a clear answer on returns.
          </p>
        </div>

        {/* Blade Banner CTA to /onboarding */}
        <div className="flex flex-wrap items-center gap-3">
          <Link
            href="/onboarding"
            className="inline-flex items-center gap-2 px-4 py-2.5 rounded-lg bg-[#0052FF] hover:bg-[#0043D1] text-[#FFFFFF] font-semibold text-xs sm:text-sm transition-colors cursor-pointer relative z-10"
          >
            <ShieldCheck className="w-4 h-4 text-white" />
            <span>How It Works &amp; Live Tour</span>
            <ArrowRight className="w-4 h-4 text-white" />
          </Link>
        </div>

        {/* 4-Stat Ticker (Authentic Architecture Telemetry) */}
        <div className="grid grid-cols-2 md:grid-cols-4 gap-3 pt-1">
          <div className="p-3.5 rounded-md bg-blade-canvas-elevated border border-blade-canvas-border flex flex-col gap-0.5 hover:border-[#0052FF] transition-all">
            <span className="text-[10px] font-mono text-blade-text-muted uppercase tracking-wider flex items-center gap-1 truncate whitespace-nowrap">
              <Database className="w-3 h-3 text-blade-primary-accent shrink-0" />
              <span className="sm:hidden">CATALOG</span>
              <span className="hidden sm:inline">Verified Catalog</span>
            </span>
            <span className="text-base sm:text-lg font-black text-blade-text-primary font-mono tabular-nums flex items-center">
              {skuCount ? Number(skuCount).toLocaleString('en-IN') : '10,032'} Products
            </span>
            <span className="text-[10px] text-[#A1A1AA] font-mono font-medium truncate">
              <span className="sm:hidden">Verified Brands</span>
              <span className="hidden sm:inline">100% Authentic Brands</span>
            </span>
          </div>

          <div className="p-3.5 rounded-md bg-blade-canvas-elevated border border-blade-canvas-border flex flex-col gap-0.5 hover:border-[#0052FF] transition-all">
            <span className="text-[10px] font-mono text-blade-text-muted uppercase tracking-wider flex items-center gap-1 truncate whitespace-nowrap">
              <Network className="w-3 h-3 text-[#0052FF] shrink-0" />
              <span className="sm:hidden">SEARCH</span>
              <span className="hidden sm:inline">Instant Search &amp; Bundles</span>
            </span>
            <span className="text-base sm:text-lg font-black text-blade-text-primary font-mono tabular-nums">Smart Matching</span>
            <span className="text-[10px] text-[#A1A1AA] font-mono font-medium truncate">
              <span className="sm:hidden">Hybrid Search</span>
              <span className="hidden sm:inline">&lt;1ms Instant Query Engine</span>
            </span>
          </div>

          <div className="p-3.5 rounded-md bg-blade-canvas-elevated border border-blade-canvas-border flex flex-col gap-0.5 hover:border-[#0052FF] transition-all">
            <span className="text-[10px] font-mono text-blade-text-muted uppercase tracking-wider flex items-center gap-1 truncate whitespace-nowrap">
              <CreditCard className="w-3 h-3 text-[#059669] shrink-0" />
              <span className="sm:hidden">SPLIT PAY</span>
              <span className="hidden sm:inline">Flexible Pay &amp; Split Pay</span>
            </span>
            <span className="text-base sm:text-lg font-black text-blade-text-primary font-mono tabular-nums">3-Part Split</span>
            <span className="text-[10px] text-[#A1A1AA] font-mono font-medium truncate">
              <span className="sm:hidden">3-Tranche Escrow</span>
              <span className="hidden sm:inline">Milestone-Safe Escrow</span>
            </span>
          </div>

          <div className="p-3.5 rounded-md bg-blade-canvas-elevated border border-blade-canvas-border flex flex-col gap-0.5 hover:border-[#0052FF] transition-all">
            <span className="text-[10px] font-mono text-blade-text-muted uppercase tracking-wider flex items-center gap-1 truncate whitespace-nowrap">
              <ShieldCheck className="w-3 h-3 text-blade-primary-accent shrink-0" />
              <span className="sm:hidden">RETURNS</span>
              <span className="hidden sm:inline">Buyer Protection</span>
            </span>
            <span className="text-base sm:text-lg font-black text-blade-text-primary font-mono tabular-nums">
              Instant Returns
            </span>
            <span className="text-[10px] text-[#A1A1AA] font-mono font-medium truncate">
              <span className="sm:hidden">Policy Backed</span>
              <span className="hidden sm:inline">100% Statutory Guarantee</span>
            </span>
          </div>
        </div>

        {/* Quick Launch Pills */}
        <div className="flex items-center gap-2 flex-wrap pt-2 border-t border-blade-canvas-border">
          <span className="text-[11px] font-mono text-blade-text-muted flex items-center gap-1">
            Popular Searches:
          </span>
          {quickPrompts.map((p, idx) => (
            <button
              key={idx}
              onClick={() => {
                if (effectiveLoading) return;
                onQuickPrompt(p.query);
                if (typeof document !== 'undefined') {
                  document.getElementById('workbench-command-feed')?.scrollIntoView({ behavior: 'smooth', block: 'start' });
                }
              }}
              disabled={effectiveLoading}
              className="px-3 py-1 rounded-[5px] bg-[#1E1E1E] hover:bg-[#141414] border border-[#27272A] hover:border-[#0052FF] text-[11px] text-[#A1A1AA] hover:text-[#FAFAFA] transition-colors font-mono active:scale-95 flex items-center gap-1.5 disabled:opacity-50 disabled:cursor-not-allowed cursor-pointer"
            >
              <span>{p.label}</span>
              <ArrowRight className="w-2.5 h-2.5 text-blade-primary-accent" />
            </button>
          ))}
        </div>
      </div>
    </div>
  );
};

