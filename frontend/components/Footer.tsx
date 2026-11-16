'use client';

import React, { useState, useEffect } from 'react';
import Link from 'next/link';
import { AgenticCommerceLogo } from '@/components/AgenticCommerceLogo';
import { getApiEndpoint } from '@/utils/apiConfig';
import { ShieldCheck, Activity, Lock, Cpu, GitFork } from 'lucide-react';

export const Footer = () => {
  const [latencyMs, setLatencyMs] = useState<number | null>(null);
  const [isHealthy, setIsHealthy] = useState<boolean>(true);

  useEffect(() => {
    let isMounted = true;
    const checkHealth = async () => {
      try {
        const start = performance.now();
        const res = await fetch(getApiEndpoint('/health/live'), { cache: 'no-store' });
        const duration = Math.round(performance.now() - start);
        if (isMounted) {
          if (res.ok) {
            setLatencyMs(duration);
            setIsHealthy(true);
          } else {
            setIsHealthy(false);
          }
        }
      } catch {
        if (isMounted) {
          setIsHealthy(false);
        }
      }
    };

    checkHealth();
    const interval = setInterval(checkHealth, 30000);
    return () => {
      isMounted = false;
      clearInterval(interval);
    };
  }, []);

  const openCookiePreferences = (e: React.MouseEvent) => {
    e.preventDefault();
    if (typeof window !== 'undefined') {
      window.dispatchEvent(new CustomEvent('open_cookie_preferences'));
    }
  };

  return (
    <footer className="w-full border-t border-[#27272A] bg-[#0A0A0A] text-[#A1A1AA] mt-auto text-xs font-sans">
      <div className="max-w-[1536px] mx-auto px-4 sm:px-6 lg:px-8 py-12">
        <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-12 gap-8 lg:gap-12">
          {/* Col 1: Brand & Live Latency Pill (4 Cols) */}
          <div className="lg:col-span-4 space-y-4">
            <div className="flex items-center gap-2.5">
              <AgenticCommerceLogo className="w-6 h-6" fill="#0052FF" />
              <span className="text-base font-black tracking-tight text-[#FAFAFA] font-mono">
                Agentic Commerce
              </span>
            </div>
            <p className="text-xs text-[#A1A1AA] leading-relaxed max-w-sm">
              A store where agents negotiate prices, split payments, and settle returns against written policy.
            </p>
            <div className="pt-2">
              <div className="inline-flex items-center gap-2.5 px-3 py-1.5 rounded-full bg-[#141414] border border-[#27272A] text-[11px] font-mono">
                <span
                  className={`w-2 h-2 rounded-full ${
                    isHealthy ? 'bg-[#059669] animate-pulse' : 'bg-[#DC2626]'
                  }`}
                />
                <span className="text-[#FAFAFA] font-semibold">
                  {isHealthy ? 'All Systems Operational' : 'Service Notice'}
                </span>
                <span className="text-[#3F3F46]">|</span>
                <span className="text-white font-bold uppercase text-[9px] tracking-wider bg-[#059669] px-1.5 py-0.5 rounded">
                  Verified Safe
                </span>
              </div>
            </div>
          </div>

          {/* Col 2: Storefront Navigation (2 Cols) */}
          <div className="lg:col-span-2 space-y-3">
            <h4 className="text-xs font-bold uppercase tracking-wider text-[#FAFAFA] font-mono">
              Storefront
            </h4>
            <ul className="space-y-2 text-xs">
              <li>
                <Link href="/products" className="hover:text-blade-primary-accent transition-colors">
                  Product Catalog
                </Link>
              </li>
              <li>
                <Link href="/orders" className="hover:text-blade-primary-accent transition-colors">
                  Order Receipts
                </Link>
              </li>
              <li>
                <Link href="/profile" className="hover:text-blade-primary-accent transition-colors">
                  Loyalty & Mandates
                </Link>
              </li>
              <li>
                <Link href="/resolution" className="hover:text-blade-primary-accent transition-colors">
                  Resolution Desk
                </Link>
              </li>
            </ul>
          </div>

          {/* Col 3: Architecture & Developers (3 Cols) */}
          <div className="lg:col-span-3 space-y-3">
            <h4 className="text-xs font-bold uppercase tracking-wider text-[#FAFAFA] font-mono">
              Architecture & OSS
            </h4>
            <ul className="space-y-2 text-xs">
              <li>
                <Link href="/agents" className="hover:text-blade-primary-accent transition-colors flex items-center gap-1.5">
                  <Activity className="w-3 h-3 text-blade-primary-accent" />
                  <span>Swarm Orchestrator</span>
                </Link>
              </li>
              <li>
                <Link href="/docs" className="hover:text-blade-primary-accent transition-colors">
                  Interactive Specifications & API
                </Link>
              </li>
              <li>
                <a
                  href="https://github.com/manishsharma-ops/agenticCommerce"
                  target="_blank"
                  rel="noopener noreferrer"
                  className="hover:text-blade-primary-accent transition-colors flex items-center gap-1.5"
                >
                  <GitFork className="w-3 h-3 text-[#A1A1AA]" />
                  <span>GitHub Repository</span>
                </a>
              </li>
            </ul>
          </div>

          {/* Col 4: System Architecture (3 Cols) */}
          <div className="lg:col-span-3 space-y-3">
            <h4 className="text-xs font-bold uppercase tracking-wider text-[#FAFAFA] font-mono">
              System Architecture
            </h4>
            <div className="space-y-2 text-[11px] font-mono text-[#A1A1AA] leading-tight">
              <div className="flex items-center gap-2">
                <span className="w-1.5 h-1.5 rounded-full bg-[#0052FF] shrink-0" />
                <span className="text-[#FAFAFA] font-semibold">FastAPI Async + Next.js 16</span>
              </div>
              <div className="flex items-center gap-2">
                <span className="w-1.5 h-1.5 rounded-full bg-[#059669] shrink-0" />
                <span className="text-[#FAFAFA] font-semibold">Supabase pgvector + RLS</span>
              </div>
              <div className="flex items-center gap-2">
                <span className="w-1.5 h-1.5 rounded-full bg-[#D97706] shrink-0" />
                <span className="text-[#FAFAFA] font-semibold">Upstash Redis Streams</span>
              </div>
              <div className="flex items-center gap-2">
                <span className="w-1.5 h-1.5 rounded-full bg-[#0035A8] shrink-0" />
                <span className="text-[#FAFAFA] font-semibold">JSON-RPC 2.0 MCP</span>
              </div>
            </div>
          </div>
        </div>

        {/* Bottom Bar: Legal & Engine Metadata */}
        <div className="mt-12 pt-6 border-t border-[#27272A] flex flex-col sm:flex-row justify-between items-center gap-4 text-[11px] text-[#71717A] font-mono">
          <div className="flex items-center gap-3">
            <span>&copy; {new Date().getFullYear()} Agentic Commerce Engine Inc.</span>
            <span className="hidden sm:inline">&bull;</span>
            <span className="flex items-center gap-1 text-[#A1A1AA]">
              <Lock className="w-3 h-3 text-[#059669]" />
              <span>Razorpay Level-1 Vault</span>
            </span>
          </div>

          <div className="flex items-center gap-2 text-[#A1A1AA]">
            <Cpu className="w-3 h-3 text-blade-primary-accent" />
            <span>Enterprise Commerce Platform</span>
          </div>

          <div className="flex items-center gap-4">
            <Link href="/privacy" className="hover:text-[#FAFAFA] transition-colors">
              Privacy
            </Link>
            <Link href="/terms" className="hover:text-[#FAFAFA] transition-colors">
              Terms
            </Link>
            <button
              type="button"
              onClick={() => window.dispatchEvent(new CustomEvent('open_cookie_preferences'))}
              className="hover:text-[#FAFAFA] transition-colors cursor-pointer"
            >
              Cookies
            </button>
          </div>
        </div>
      </div>
    </footer>
  );
};
