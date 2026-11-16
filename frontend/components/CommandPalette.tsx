'use client';

import React, { useState, useEffect, useRef, useMemo, useCallback } from 'react';
import { useRouter } from 'next/navigation';
import ReactDOM from 'react-dom';
import { useBodyScrollLock } from '@/hooks/useBodyScrollLock';
import {
  Search,
  Network,
  ShoppingBag,
  PackageCheck,
  ShieldCheck,
  Layers,
  BookOpen,
  UserCheck,
  Compass,
  ArrowRight,
  Sliders,
} from 'lucide-react';

interface PaletteItem {
  id: string;
  category: 'Navigation' | 'Categories' | 'Workbench Prompts';
  title: string;
  subtitle: string;
  icon: React.ComponentType<{ className?: string }>;
  action: () => void;
  keywords: string[];
}

export default function CommandPalette() {
  const [isOpen, setIsOpen] = useState(false);
  const [query, setQuery] = useState('');
  const [selectedIndex, setSelectedIndex] = useState(0);
  const [mounted, setMounted] = useState(false);
  const inputRef = useRef<HTMLInputElement>(null);
  const router = useRouter();

  useBodyScrollLock(isOpen);

  useEffect(() => {
    setMounted(true);
  }, []);

  const closePalette = useCallback(() => {
    setIsOpen(false);
    setQuery('');
    setSelectedIndex(0);
  }, []);

  const openPalette = useCallback(() => {
    setIsOpen(true);
    setSelectedIndex(0);
    setTimeout(() => {
      inputRef.current?.focus();
    }, 50);
  }, []);

  // Global hotkeys (Cmd+K / Ctrl+K / Escape)
  useEffect(() => {
    const handleKeyDown = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'k') {
        e.preventDefault();
        if (isOpen) {
          closePalette();
        } else {
          openPalette();
        }
      } else if (e.key === 'Escape' && isOpen) {
        e.preventDefault();
        closePalette();
      }
    };

    const handleCustomOpen = () => {
      openPalette();
    };

    window.addEventListener('keydown', handleKeyDown);
    window.addEventListener('agentic:open_command_palette', handleCustomOpen);

    return () => {
      window.removeEventListener('keydown', handleKeyDown);
      window.removeEventListener('agentic:open_command_palette', handleCustomOpen);
    };
  }, [isOpen, openPalette, closePalette]);

  const runWorkbenchPrompt = useCallback((promptText: string) => {
    closePalette();
    if (typeof window !== 'undefined' && window.location.pathname === '/') {
      window.history.replaceState(null, '', '/?q=' + encodeURIComponent(promptText));
      window.dispatchEvent(new CustomEvent('agentic:execute_workbench_prompt', { detail: { query: promptText } }));
    } else {
      router.push('/?q=' + encodeURIComponent(promptText));
    }
  }, [closePalette, router]);

  const items = useMemo<PaletteItem[]>(() => {
    return [
      // Navigation
      {
        id: 'nav-home',
        category: 'Navigation',
        title: 'Shopping Assistant',
        subtitle: 'Natural language search, product specs & bundle recommendations',
        icon: Network,
        keywords: ['home', 'workbench', 'search', 'chat', 'query', 'assistant'],
        action: () => {
          router.push('/');
          closePalette();
        },
      },
      {
        id: 'nav-products',
        category: 'Navigation',
        title: 'Catalog Products',
        subtitle: '10,800+ authentic manufacturer SKUs with live stock',
        icon: ShoppingBag,
        keywords: ['products', 'catalog', 'skus', 'items', 'store', 'shop'],
        action: () => {
          router.push('/products');
          closePalette();
        },
      },
      {
        id: 'nav-orders',
        category: 'Navigation',
        title: 'My Orders',
        subtitle: 'Track order delivery, milestone splits & tax invoices',
        icon: PackageCheck,
        keywords: ['orders', 'settlements', 'tranches', 'invoices', 'receipts'],
        action: () => {
          router.push('/orders');
          closePalette();
        },
      },
      {
        id: 'nav-resolution',
        category: 'Navigation',
        title: 'Returns & Refunds',
        subtitle: '1-click returns, replacements, and warranty claims',
        icon: ShieldCheck,
        keywords: ['resolution', 'disputes', 'refunds', 'claims', 'returns', 'warranty'],
        action: () => {
          router.push('/resolution');
          closePalette();
        },
      },
      {
        id: 'nav-agents',
        category: 'Navigation',
        title: 'Multi-Agent Swarm',
        subtitle: 'Live message bus telemetry & swarm dispatch',
        icon: Layers,
        keywords: ['agents', 'swarm', 'telemetry', 'bus', 'a2a', 'checkpoints'],
        action: () => {
          router.push('/agents');
          closePalette();
        },
      },
      {
        id: 'nav-docs',
        category: 'Navigation',
        title: 'Architecture Docs',
        subtitle: 'System flows, CRAG pipelines & Mermaid diagrams',
        icon: BookOpen,
        keywords: ['docs', 'architecture', 'mermaid', 'diagrams', 'spec'],
        action: () => {
          router.push('/docs');
          closePalette();
        },
      },
      {
        id: 'nav-profile',
        category: 'Navigation',
        title: 'Shopper Identity',
        subtitle: 'Wallet balance, e-mandates & loyalty tier',
        icon: UserCheck,
        keywords: ['profile', 'identity', 'wallet', 'mandates', 'account'],
        action: () => {
          router.push('/profile');
          closePalette();
        },
      },
      {
        id: 'nav-settings',
        category: 'Navigation',
        title: 'Settings & Cloud LLM',
        subtitle: 'Configure OpenRouter API keys, custom model selection & spend limits',
        icon: Sliders,
        keywords: ['settings', 'config', 'llm', 'openrouter', 'model', 'api key', 'limits'],
        action: () => {
          router.push('/settings');
          closePalette();
        },
      },
      {
        id: 'nav-onboarding',
        category: 'Navigation',
        title: 'How It Works & Live Tour',
        subtitle: 'Interactive guide to smart search, split pay & instant returns',
        icon: Compass,
        keywords: ['onboarding', 'walkthrough', 'guide', 'tutorial', 'start'],
        action: () => {
          router.push('/onboarding');
          closePalette();
        },
      },

      // Categories
      {
        id: 'cat-electronics',
        category: 'Categories',
        title: 'Electronics & Monitors',
        subtitle: '4K QD-OLED, mechanical peripherals & studio mics',
        icon: ShoppingBag,
        keywords: ['electronics', 'monitors', 'audio', 'mic', 'shure', 'elgato', 'sony'],
        action: () => {
          router.push('/products?category=Electronics');
          closePalette();
        },
      },
      {
        id: 'cat-wearables',
        category: 'Categories',
        title: 'Wearables & Audio',
        subtitle: 'Smartwatches, ANC earbuds & sport fitness trackers',
        icon: ShoppingBag,
        keywords: ['wearables', 'smartwatch', 'earbuds', 'boat', 'noise', 'fire-boltt'],
        action: () => {
          router.push('/products?category=Wearables');
          closePalette();
        },
      },
      {
        id: 'cat-power',
        category: 'Categories',
        title: 'Power & Charging',
        subtitle: '20,000mAh power banks, GaN chargers & magnetic docks',
        icon: ShoppingBag,
        keywords: ['power', 'powerbank', 'chargers', 'gan', 'cables', 'battery'],
        action: () => {
          router.push('/products?category=Power');
          closePalette();
        },
      },
      {
        id: 'cat-apparel',
        category: 'Categories',
        title: 'Apparel & Denim',
        subtitle: "Authentic Levi's 501/511, jackets & activewear",
        icon: ShoppingBag,
        keywords: ['apparel', 'denim', 'jeans', 'levis', 'wrogn', 'jackets'],
        action: () => {
          router.push('/products?category=Apparel');
          closePalette();
        },
      },
      {
        id: 'cat-dairy',
        category: 'Categories',
        title: 'Perishable Dairy',
        subtitle: 'A2 whole milk, artisan cheeses & organic curd',
        icon: ShoppingBag,
        keywords: ['dairy', 'milk', 'curd', 'cheese', 'paneer', 'perishable'],
        action: () => {
          router.push('/products?category=Dairy');
          closePalette();
        },
      },
      {
        id: 'cat-bakery',
        category: 'Categories',
        title: 'Artisan Bakery',
        subtitle: 'Sourdough loaves, whole wheat baguettes & croissants',
        icon: ShoppingBag,
        keywords: ['bakery', 'bread', 'sourdough', 'croissant', 'baguette'],
        action: () => {
          router.push('/products?category=Bakery');
          closePalette();
        },
      },

      // Direct Workbench Prompts
      {
        id: 'prompt-monitor',
        category: 'Workbench Prompts',
        title: 'Find 4K QD-OLED monitors under ₹1,15,000',
        subtitle: 'Run facet-hybrid retrieval with budget constraint',
        icon: Compass,
        keywords: ['prompt', 'monitor', '4k', 'budget', '115000', 'oled'],
        action: () => {
          runWorkbenchPrompt('Find 4K QD-OLED monitors under ₹1,15,000');
        },
      },
      {
        id: 'prompt-smartwatch',
        category: 'Workbench Prompts',
        title: 'Buy Noise ColorFit smartwatch below ₹2,500',
        subtitle: 'Trigger inline checkout preview with ₹2,500 budget cap',
        icon: ShoppingBag,
        keywords: ['prompt', 'smartwatch', 'noise', 'colorfit', 'buy', 'checkout', '2500'],
        action: () => {
          runWorkbenchPrompt('Buy Noise ColorFit smartwatch below ₹2,500');
        },
      },
      {
        id: 'prompt-nego',
        category: 'Workbench Prompts',
        title: 'Negotiate bulk 10x 20000mAh power banks',
        subtitle: 'Volume discount range calculator',
        icon: Network,
        keywords: ['prompt', 'negotiate', 'bulk', 'power bank', 'powerbank', 'discount'],
        action: () => {
          runWorkbenchPrompt('Negotiate bulk 10x 20000mAh power banks');
        },
      },
      {
        id: 'prompt-resolution',
        category: 'Workbench Prompts',
        title: 'Evaluate spoiled dairy freshness claim in AI Workbench',
        subtitle: 'Maker-Checker policy adjudication for perishable dairy',
        icon: ShieldCheck,
        keywords: ['prompt', 'resolve', 'curd', 'milk', 'dairy', 'freshness', 'claim'],
        action: () => {
          runWorkbenchPrompt('Evaluate spoiled dairy freshness claim in AI Workbench');
        },
      },
    ];
  }, [router, closePalette, runWorkbenchPrompt]);

  const filteredItems = useMemo(() => {
    const trimmed = query.trim();
    if (!trimmed) return items;
    const q = trimmed.toLowerCase();
    const matched = items.filter(
      (item) =>
        item.title.toLowerCase().includes(q) ||
        item.subtitle.toLowerCase().includes(q) ||
        item.keywords.some((k) => k.toLowerCase().includes(q))
    );

    const customAction: PaletteItem = {
      id: 'custom-query-workbench',
      category: 'Workbench Prompts',
      title: `Search "${trimmed}" with Shopping Assistant ->`,
      subtitle: 'Natural language search and smart product recommendations',
      icon: Network,
      keywords: [trimmed],
      action: () => {
        runWorkbenchPrompt(trimmed);
      },
    };

    return [customAction, ...matched];
  }, [items, query, runWorkbenchPrompt]);

  const handleKeyDown = (e: React.KeyboardEvent) => {
    if (e.key === 'ArrowDown') {
      e.preventDefault();
      setSelectedIndex((prev) => (prev + 1) % Math.max(1, filteredItems.length));
    } else if (e.key === 'ArrowUp') {
      e.preventDefault();
      setSelectedIndex((prev) =>
        prev <= 0 ? filteredItems.length - 1 : prev - 1
      );
    } else if (e.key === 'Enter') {
      e.preventDefault();
      if (filteredItems[selectedIndex]) {
        filteredItems[selectedIndex].action();
      }
    }
  };

  if (!mounted || !isOpen) return null;

  return ReactDOM.createPortal(
    <div
      role="dialog"
      aria-modal="true"
      aria-label="Command Palette"
      className="fixed inset-0 z-[200] flex items-start justify-center pt-[10vh] sm:pt-[12vh] p-4 bg-black"
      onClick={closePalette}
    >
      <div
        className="w-full max-w-2xl bg-[#141414] border border-[#27272A] rounded-xl overflow-hidden flex flex-col max-h-[75vh]"
        onClick={(e) => e.stopPropagation()}
      >
        {/* Search Input Bar */}
        <div className="flex items-center gap-3 px-4 py-3.5 border-b border-[#27272A] bg-[#1E1E1E] shrink-0">
          <Search className="w-5 h-5 text-[#71717A] shrink-0" />
          <input
            ref={inputRef}
            type="text"
            value={query}
            onChange={(e) => {
              setQuery(e.target.value);
              setSelectedIndex(0);
            }}
            onKeyDown={handleKeyDown}
            placeholder="Type a command, route, category, or query..."
            className="w-full bg-transparent text-[#FAFAFA] placeholder-[#71717A] text-sm focus:outline-none"
          />
          <kbd className="hidden sm:inline-flex items-center gap-0.5 px-2 py-0.5 text-[11px] font-mono text-[#71717A] bg-[#0A0A0A] border border-[#27272A] rounded">
            ESC
          </kbd>
        </div>

        {/* Results List */}
        <div className="flex-1 overflow-y-auto overscroll-contain p-2 space-y-1">
          {filteredItems.length === 0 ? (
            <div className="py-8 text-center text-[#71717A] text-sm">
              No matching commands or routes found for &ldquo;{query}&rdquo;
            </div>
          ) : (
            filteredItems.map((item, idx) => {
              const Icon = item.icon;
              const isSelected = idx === selectedIndex;
              return (
                <button
                  key={item.id}
                  type="button"
                  onClick={item.action}
                  onMouseEnter={() => setSelectedIndex(idx)}
                  className={`w-full flex items-center justify-between gap-3 px-3.5 py-2.5 rounded-lg text-left transition-colors cursor-pointer ${
                    isSelected
                      ? 'bg-[#1E1E1E] border border-[#0052FF] text-[#FAFAFA]'
                      : 'text-[#A1A1AA] hover:bg-[#1E1E1E] border border-transparent'
                  }`}
                >
                  <div className="flex items-center gap-3 min-w-0">
                    <div
                      className={`p-1.5 rounded-md shrink-0 ${
                        isSelected
                          ? 'bg-[#0A0A0A] text-[#0052FF] border border-[#0052FF]'
                          : 'bg-[#0A0A0A] text-[#71717A] border border-[#27272A]'
                      }`}
                    >
                      <Icon className="w-4 h-4" />
                    </div>
                    <div className="min-w-0">
                      <div className="text-sm font-medium text-[#FAFAFA] truncate">
                        {item.title}
                      </div>
                      <div className="text-xs text-[#71717A] truncate">
                        {item.subtitle}
                      </div>
                    </div>
                  </div>
                  <div className="flex items-center gap-2 shrink-0">
                    <span className="text-[10px] uppercase tracking-wider text-[#71717A] px-1.5 py-0.5 rounded bg-[#0A0A0A] border border-[#27272A]">
                      {item.category}
                    </span>
                    {isSelected && (
                      <ArrowRight className="w-4 h-4 text-[#0052FF]" />
                    )}
                  </div>
                </button>
              );
            })
          )}
        </div>

        {/* Bottom Keyboard Legend */}
        <div className="flex items-center justify-between px-4 py-2.5 border-t border-[#27272A] bg-[#1E1E1E] text-[11px] text-[#71717A] shrink-0">
          <div className="flex items-center gap-3">
            <span className="flex items-center gap-1">
              <kbd className="px-1.5 py-0.5 rounded bg-[#1E1E1E] border border-[#27272A] text-[10px]">
                ↑
              </kbd>
              <kbd className="px-1.5 py-0.5 rounded bg-[#1E1E1E] border border-[#27272A] text-[10px]">
                ↓
              </kbd>
              Navigate
            </span>
            <span className="flex items-center gap-1">
              <kbd className="px-1.5 py-0.5 rounded bg-[#1E1E1E] border border-[#27272A] text-[10px]">
                ↵
              </kbd>
              Select
            </span>
          </div>
          <span>Press ESC to close</span>
        </div>
      </div>
    </div>,
    document.body
  );
}
