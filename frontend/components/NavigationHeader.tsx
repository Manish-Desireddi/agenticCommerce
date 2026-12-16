'use client';

import React, { useState, useEffect, useRef } from 'react';
import Link from 'next/link';
import { usePathname } from 'next/navigation';
import {
  ShoppingCart,
  Sliders,
  UserCheck,
  Menu,
  X,
  LogIn,
  LogOut,
  LayoutGrid,
  PackageCheck,
  Scale,
  Network,
  BookOpen,
  Activity,
  Search,
  ChevronDown,
} from 'lucide-react';
import { useConfig } from '@/context/ConfigContext';
import { useCart } from '@/context/CartContext';
import { useAuth } from '@/context/AuthContext';
import { authFetch } from '@/utils/apiConfig';
import { motion, AnimatePresence } from 'framer-motion';
import { AgenticCommerceLogo } from '@/components/AgenticCommerceLogo';
import { LiveAgentTelemetryDrawer } from '@/components/LiveAgentTelemetryDrawer';
import { formatINR } from '@/utils/formatters';
import { useSafeTriangle } from '@/hooks/useSafeTriangle';

interface NavigationHeaderProps {
  cartItemCount?: number;
  onOpenCart?: () => void;
  latencyMs?: number | null;
}

const NAV_ITEMS = [
  { label: 'Catalog', href: '/products', icon: LayoutGrid },
  { label: 'Orders', href: '/orders', icon: PackageCheck },
  { label: 'Returns', href: '/resolution', icon: Scale },
  { label: 'Agents', href: '/agents', icon: Network },
  { label: 'How It Works', href: '/docs', icon: BookOpen },
];

const CATEGORY_ITEMS = [
  { label: 'Electronics & Peripherals', href: '/products?category=Electronics', desc: '4K QD-OLED, Shure, Elgato' },
  { label: 'Wearables & Audio', href: '/products?category=Wearables', desc: 'Smartwatches, boAt, Noise' },
  { label: 'Power & Charging', href: '/products?category=Power', desc: '20,000mAh, GaN chargers' },
  { label: 'Apparel & Denim', href: '/products?category=Apparel', desc: "Levi's 501, Wrogn jackets" },
  { label: 'Perishable Dairy', href: '/products?category=Dairy', desc: 'A2 whole milk, organic curd' },
  { label: 'Artisan Bakery', href: '/products?category=Bakery', desc: 'Sourdough loaves, croissants' },
];

function MobileNavDrawer({
  isOpen,
  onClose,
  pathname,
  onOpenTelemetry,
  isDebugMode,
}: {
  isOpen: boolean;
  onClose: () => void;
  pathname: string;
  onOpenTelemetry: () => void;
  isDebugMode: boolean;
}) {
  return (
    <AnimatePresence>
      {isOpen && (
        <motion.nav
          id="mobile-nav-menu"
          initial={{ opacity: 0, y: -8 }}
          animate={{ opacity: 1, y: 0 }}
          exit={{ opacity: 0, y: -8 }}
          transition={{ duration: 0.18, ease: 'easeOut' }}
          className="lg:hidden border-t border-[#27272A] bg-[#141414] px-4 py-3 flex flex-col gap-1 overflow-hidden font-sans"
          aria-label="Mobile Navigation Menu"
        >
          <button
            type="button"
            onClick={() => {
              onClose();
              window.dispatchEvent(new CustomEvent('agentic:open_command_palette'));
            }}
            className="text-sm font-semibold py-2.5 px-3 rounded-md flex items-center justify-between text-[#A1A1AA] hover:text-[#FAFAFA] bg-[#1E1E1E] border border-[#27272A] mb-1"
          >
            <span className="flex items-center gap-2.5">
              <Search className="w-4 h-4 text-[#0052FF]" />
              Command Palette
            </span>
            <kbd className="px-1.5 py-0.5 text-[10px] font-mono text-[#71717A] bg-[#0A0A0A] border border-[#27272A] rounded">
              ⌘K
            </kbd>
          </button>

          {NAV_ITEMS.map((item) => {
            const isActive = pathname === item.href;
            const Icon = item.icon;
            return (
              <Link
                key={item.href}
                href={item.href}
                onClick={() => onClose()}
                className={`text-sm font-semibold py-2.5 px-3 rounded-md flex items-center gap-2.5 transition-colors cursor-pointer ${
                  isActive
                    ? 'bg-[#1E1E1E] text-[#0052FF] border border-[#0052FF]'
                    : 'text-[#FAFAFA] hover:bg-[#1E1E1E] border border-transparent'
                }`}
              >
                <Icon className={`w-4 h-4 ${isActive ? 'text-[#0052FF]' : 'text-[#A1A1AA]'}`} />
                {item.label}
              </Link>
            );
          })}

          <Link
            href="/profile"
            onClick={() => onClose()}
            className={`text-sm font-semibold py-2.5 px-3 rounded-md flex items-center gap-2.5 transition-colors cursor-pointer ${
              pathname === '/profile'
                ? 'bg-[#1E1E1E] text-[#0052FF] border border-[#0052FF]'
                : 'text-[#FAFAFA] hover:bg-[#1E1E1E] border border-transparent'
            }`}
          >
            <UserCheck className="w-4 h-4 text-[#059669]" />
            My Profile
          </Link>

          <Link
            href="/settings"
            onClick={() => onClose()}
            className={`text-sm font-semibold py-2.5 px-3 rounded-md flex items-center gap-2.5 transition-colors cursor-pointer ${
              pathname === '/settings'
                ? 'bg-[#1E1E1E] text-[#0052FF] border border-[#0052FF]'
                : 'text-[#FAFAFA] hover:bg-[#1E1E1E] border border-transparent'
            }`}
          >
            <Sliders className="w-4 h-4 text-[#A1A1AA]" />
            Settings &amp; AI Model
          </Link>

          {isDebugMode && (
            <button
              onClick={() => {
                onClose();
                onOpenTelemetry();
              }}
              className="text-sm font-semibold py-2.5 px-3 rounded-md flex items-center gap-2.5 text-[#FAFAFA] hover:bg-[#1E1E1E] transition-colors cursor-pointer text-left border border-transparent"
            >
              <Activity className="w-4 h-4 text-[#059669]" />
              Live Agent Telemetry
            </button>
          )}
        </motion.nav>
      )}
    </AnimatePresence>
  );
}

export const NavigationHeader: React.FC<NavigationHeaderProps> = ({
  cartItemCount,
  onOpenCart,
}) => {
  const { setIsSettingsOpen } = useConfig();
  const { cartItems, setIsCartOpen } = useCart();
  const { user, logout } = useAuth();
  const [isMobileMenuOpen, setIsMobileMenuOpen] = useState(false);
  const [isTelemetryOpen, setIsTelemetryOpen] = useState(false);
  // Sign-out ends the session and clears the cart, so it takes a second click within a few seconds.
  const [confirmingSignOut, setConfirmingSignOut] = useState(false);
  useEffect(() => {
    if (!confirmingSignOut) return;
    const timer = setTimeout(() => setConfirmingSignOut(false), 4000);
    return () => clearTimeout(timer);
  }, [confirmingSignOut]);
  const handleSignOutClick = () => {
    if (!confirmingSignOut) {
      setConfirmingSignOut(true);
      return;
    }
    setConfirmingSignOut(false);
    logout();
  };
  const [storeCreditBalance, setStoreCreditBalance] = useState<number>(0);
  const [isDebugMode, setIsDebugMode] = useState<boolean>(false);
  const [isCategoryMenuOpen, setIsCategoryMenuOpen] = useState<boolean>(false);
  const categorySubmenuRef = useRef<HTMLDivElement>(null);
  const pathname = usePathname();

  const {
    handleTriggerMouseLeave,
    handleSubmenuMouseEnter,
    handleSubmenuMouseLeave,
    clearCloseTimer,
  } = useSafeTriangle({
    submenuRef: categorySubmenuRef,
    isOpen: isCategoryMenuOpen,
    onClose: () => setIsCategoryMenuOpen(false),
    gracePeriodMs: 180,
  });

  useEffect(() => {
    if (typeof window !== 'undefined') {
      const params = new URLSearchParams(window.location.search);
      const debugParam = params.get('debug') === '1' || params.get('debug') === 'true';
      const storageDebug = localStorage.getItem('agentic_dev_mode') === 'true' || localStorage.getItem('agentic_dev_mode') === '1';
      setIsDebugMode(debugParam || storageDebug);
    }
  }, []);

  useEffect(() => {
    let active = true;
    const fetchBalance = async () => {
      const token = typeof window !== 'undefined'
        ? (localStorage.getItem('access_token') || localStorage.getItem('agentic_auth_token') || localStorage.getItem('sb-access-token'))
        : null;
      if (!token) return;
      try {
        const res = await authFetch('/auth/profile');
        if (res.ok) {
          const data = await res.json();
          if (active && data && typeof data.store_credit_balance_inr === 'number') {
            setStoreCreditBalance(data.store_credit_balance_inr);
          }
        }
      } catch {}
    };
    fetchBalance();
    const handleUpdate = () => fetchBalance();
    window.addEventListener('agentic:orders_updated', handleUpdate);
    window.addEventListener('agentic:audit_updated', handleUpdate);
    window.addEventListener('agentic:wallet_updated', handleUpdate);
    return () => {
      active = false;
      window.removeEventListener('agentic:orders_updated', handleUpdate);
      window.removeEventListener('agentic:audit_updated', handleUpdate);
      window.removeEventListener('agentic:wallet_updated', handleUpdate);
    };
  }, [user]);

  useEffect(() => {
    setIsMobileMenuOpen(false);
  }, [pathname]);

  useEffect(() => {
    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape' && (isMobileMenuOpen || isTelemetryOpen)) {
        setIsMobileMenuOpen(false);
        setIsTelemetryOpen(false);
      }
    };
    window.addEventListener('keydown', handleKeyDown);
    return () => window.removeEventListener('keydown', handleKeyDown);
  }, [isMobileMenuOpen, isTelemetryOpen]);

  const totalCartCount =
    cartItemCount !== undefined
      ? cartItemCount
      : cartItems.reduce((sum, item) => sum + item.quantity, 0);

  const handleCartClick = () => {
    if (onOpenCart) {
      onOpenCart();
    } else {
      setIsCartOpen(true);
    }
  };

  return (
    <>
      <header
        className="sticky top-0 z-40 w-full bg-[#0A0A0A] text-[#FAFAFA] border-b border-[#27272A] font-sans"
      >
        <div className="w-full max-w-[94vw] 2xl:max-w-[1680px] mx-auto px-2 sm:px-8 lg:px-12 h-16 flex items-center justify-between gap-1.5 sm:gap-4 overflow-x-clip">
          {/* Left: Brand */}
          <div className="flex items-center gap-2 sm:gap-4 shrink-0 min-w-0">
            <Link
              href="/"
              onClick={() => {
                if (pathname === '/') {
                  window.scrollTo({ top: 0, behavior: 'smooth' });
                }
              }}
              className="flex items-center gap-2 sm:gap-3 shrink-0 min-w-0"
              aria-label="Agentic Commerce Home"
            >
              <div className="flex items-center justify-center shrink-0">
                <AgenticCommerceLogo className="h-7 sm:h-9 lg:h-10 w-auto" />
              </div>
              <div className="flex flex-col shrink-0 min-w-0">
                <span className="font-bold tracking-wider text-white text-[11px] max-[400px]:hidden sm:text-xs lg:hidden 2xl:inline 2xl:text-sm uppercase shrink-0 whitespace-nowrap leading-tight py-0.5">
                  AGENTIC COMMERCE
                </span>
              </div>
            </Link>
          </div>

          {/* Centered Floating Notch Dock with Sliding Framer Motion Pill */}
          <div className="hidden lg:flex items-center gap-1 bg-[#1E1E1E] border border-[#27272A] rounded-2xl px-2 py-1 relative">
            <nav className="flex items-center gap-1 text-xs font-medium relative" aria-label="Main Navigation">
              {NAV_ITEMS.map((item) => {
                const isActive = pathname === item.href;
                const Icon = item.icon;

                if (item.label === 'Catalog') {
                  return (
                    <div
                      key={item.href}
                      className="relative"
                      onMouseEnter={() => {
                        clearCloseTimer();
                        setIsCategoryMenuOpen(true);
                      }}
                      onMouseLeave={handleTriggerMouseLeave}
                    >
                      <Link
                        href={item.href}
                        className={`relative px-2.5 py-2 min-h-9 xl:px-3 text-xs rounded-md flex items-center gap-1.5 transition-colors duration-150 ${
                          isActive
                            ? 'text-[#0052FF] font-semibold'
                            : 'text-[#A1A1AA] hover:text-[#FAFAFA]'
                        }`}
                      >
                        {isActive && (
                          <motion.span
                            layoutId="active-nav-pill"
                            className="absolute inset-0 bg-[#141414] border border-[#0052FF] rounded-md -z-10"
                            transition={{ type: 'spring', stiffness: 400, damping: 32 }}
                          />
                        )}
                        <Icon className={`relative z-10 w-3.5 h-3.5 ${isActive ? 'text-[#0052FF]' : 'text-[#71717A]'}`} />
                        <span className="relative z-10">{item.label}</span>
                        <ChevronDown className={`relative z-10 w-3 h-3 text-[#71717A] transition-transform ${isCategoryMenuOpen ? 'rotate-180' : ''}`} />
                      </Link>

                      <AnimatePresence>
                        {isCategoryMenuOpen && (
                          <motion.div
                            ref={categorySubmenuRef}
                            initial={{ opacity: 0, y: 6 }}
                            animate={{ opacity: 1, y: 0 }}
                            exit={{ opacity: 0, y: 6 }}
                            transition={{ duration: 0.15 }}
                            onMouseEnter={handleSubmenuMouseEnter}
                            onMouseLeave={handleSubmenuMouseLeave}
                            className="absolute top-full left-0 mt-2 w-64 bg-[#141414] border border-[#27272A] rounded-xl p-2 z-50 flex flex-col gap-1"
                          >
                            <div className="px-3 py-1 text-[10px] font-semibold uppercase tracking-wider text-[#71717A] border-b border-[#27272A] mb-1">
                              Catalog Categories
                            </div>
                            {CATEGORY_ITEMS.map((cat) => (
                              <Link
                                key={cat.href}
                                href={cat.href}
                                onClick={() => setIsCategoryMenuOpen(false)}
                                className="flex flex-col px-3 py-1.5 rounded-lg text-left text-xs text-[#A1A1AA] hover:text-[#FAFAFA] hover:bg-[#1E1E1E] transition-colors"
                              >
                                <span className="font-medium text-[#FAFAFA]">{cat.label}</span>
                                <span className="text-[10px] text-[#71717A]">{cat.desc}</span>
                              </Link>
                            ))}
                          </motion.div>
                        )}
                      </AnimatePresence>
                    </div>
                  );
                }

                return (
                  <Link
                    key={item.href}
                    href={item.href}
                    className={`relative px-2.5 py-2 min-h-9 xl:px-3 text-xs rounded-md flex items-center gap-1.5 transition-colors duration-150 ${
                      isActive
                        ? 'text-[#0052FF] font-semibold'
                        : 'text-[#A1A1AA] hover:text-[#FAFAFA]'
                    }`}
                  >
                    {isActive && (
                      <motion.span
                        layoutId="active-nav-pill"
                        className="absolute inset-0 bg-[#141414] border border-[#0052FF] rounded-md -z-10"
                        transition={{ type: 'spring', stiffness: 400, damping: 32 }}
                      />
                    )}
                    <Icon className={`relative z-10 w-3.5 h-3.5 ${isActive ? 'text-[#0052FF]' : 'text-[#71717A]'}`} />
                    <span className="relative z-10">{item.label}</span>
                  </Link>
                );
              })}
            </nav>
          </div>

          {/* Right: Actions */}
          <div className="flex items-center gap-1 sm:gap-2 shrink-0 min-w-0">
            {/* Global Command Palette Trigger */}
            <button
              type="button"
              onClick={() => window.dispatchEvent(new CustomEvent('agentic:open_command_palette'))}
              className="h-9 flex max-[400px]:hidden items-center gap-1.5 sm:gap-2 px-2.5 sm:px-3 rounded-md bg-[#1E1E1E] hover:bg-[#141414] border border-[#27272A] hover:border-[#0052FF] text-xs text-[#A1A1AA] transition-all cursor-pointer shrink-0 focus:outline-none focus-visible:ring-2 focus-visible:ring-[#0052FF]"
              title="Open Command Palette (⌘K)"
              aria-label="Open Command Palette"
            >
              <Search className="w-3.5 h-3.5 text-[#71717A]" />
              <span className="hidden 2xl:inline text-[#A1A1AA]">Search</span>
              <kbd className="hidden lg:inline-flex items-center gap-0.5 px-1.5 py-0.5 text-[10px] font-mono text-[#71717A] bg-[#0A0A0A] border border-[#27272A] rounded">
                ⌘K
              </kbd>
            </button>
            {/* Live Agent Telemetry Button (Debug Mode Only) */}
            {isDebugMode && (
              <button
                onClick={() => setIsTelemetryOpen(true)}
                className="h-9 flex items-center gap-1.5 px-3 rounded-md bg-[#1E1E1E] hover:bg-[#141414] border border-[#27272A] hover:border-[#0052FF] text-xs font-mono text-[#059669] transition-all active:scale-95 cursor-pointer shrink-0"
                title="Open Live Agent Telemetry Drawer"
              >
                <Activity className="w-3.5 h-3.5 animate-pulse text-[#059669]" />
                <span className="hidden lg:inline text-[#A1A1AA] font-sans">Telemetry</span>
              </button>
            )}

            {/* User Profile / Auth Badge */}
            {user ? (
              <div className="hidden lg:flex items-center gap-1.5 shrink-0 min-w-0">
                <Link
                  href="/profile"
                  className="h-9 inline-flex items-center gap-1.5 px-3 rounded-md bg-[#1E1E1E] hover:bg-[#141414] border border-[#27272A] hover:border-[#0052FF] text-xs font-medium text-[#FAFAFA] transition-all shrink-0 min-w-0 max-w-[120px] sm:max-w-[160px]"
                  title={`Logged in as ${user.full_name || user.email} (${user.role}) - View Profile`}
                >
                  <UserCheck className="w-3.5 h-3.5 text-[#059669] shrink-0" />
                  <span className="truncate max-w-[75px] sm:max-w-[115px] lg:hidden 2xl:inline font-sans font-medium text-[#FAFAFA]">
                    {user.full_name || 'Agentic Shopper'}
                  </span>
                </Link>
                <button
                  onClick={handleSignOutClick}
                  aria-label={confirmingSignOut ? "Confirm sign out" : "Sign Out"}
                  title={confirmingSignOut ? "Click again to sign out" : "Sign Out"}
                  className={`h-9 w-9 inline-flex items-center justify-center rounded-md hover:bg-[#DC2626] hover:text-[#FFFFFF] border hover:border-[#DC2626] transition-colors cursor-pointer shrink-0 ${confirmingSignOut ? 'bg-[#DC2626] text-white border-[#DC2626]' : 'bg-[#1E1E1E] text-[#71717A] border-[#27272A]'}`}
                >
                  <LogOut className="w-3.5 h-3.5" />
                </button>
              </div>
            ) : (
              <Link
                href="/login"
                className="h-9 hidden sm:inline-flex items-center gap-1.5 px-3 rounded-md bg-[#1E1E1E] hover:bg-[#141414] border border-[#0052FF] text-xs font-semibold text-[#0052FF] transition-colors shrink-0"
              >
                <LogIn className="w-3.5 h-3.5" />
                <span>Sign In</span>
              </Link>
            )}

            {/* Store Credit Wallet Pill */}
            {storeCreditBalance > 0 && (
              <Link
                href="/profile"
                className="h-9 hidden lg:flex items-center gap-1.5 px-3 rounded-md bg-[#1E1E1E] hover:bg-[#141414] border border-[#059669] text-[11px] font-mono text-[#34D399] transition-colors shrink-0"
                title={`Store Credit Balance: ₹${formatINR(storeCreditBalance)}`}
              >
                <span className="w-1.5 h-1.5 rounded-full bg-[#FAFAFA] animate-pulse" />
                <span className="tabular-nums">Wallet: ₹{formatINR(storeCreditBalance)}</span>
              </Link>
            )}

            {/* Mobile Sign Out / Sign In (< md) */}
            {user ? (
              <button
                type="button"
                onClick={handleSignOutClick}
                aria-label={confirmingSignOut ? "Confirm sign out" : "Sign Out"}
                title={confirmingSignOut ? "Tap again to sign out" : "Sign Out"}
                className="h-9 w-9 lg:hidden inline-flex items-center justify-center rounded-md bg-[#1E1E1E] hover:bg-[#DC2626] text-[#71717A] hover:text-[#FFFFFF] border border-[#27272A] hover:border-[#DC2626] transition-colors cursor-pointer shrink-0 focus:outline-none focus-visible:ring-2 focus-visible:ring-[#0052FF]"
              >
                <LogOut className="w-3.5 h-3.5" />
              </button>
            ) : (
              <Link
                href="/login"
                aria-label="Sign In"
                title="Sign In"
                className="h-9 w-9 lg:hidden inline-flex items-center justify-center rounded-md bg-[#1E1E1E] hover:bg-[#141414] border border-[#0052FF] text-[#0052FF] transition-colors shrink-0 focus:outline-none focus-visible:ring-2 focus-visible:ring-[#0052FF]"
              >
                <LogIn className="w-3.5 h-3.5" />
              </Link>
            )}

            {/* Cloud LLM Settings Link - Desktop only (hidden on mobile, accessible in mobile drawer) */}
            <Link
              href="/settings"
              aria-label="Open settings and AI model"
              className={`h-9 w-9 hidden lg:inline-flex items-center justify-center rounded-md border text-xs font-mono transition-all active:scale-95 cursor-pointer shrink-0 focus:outline-none focus-visible:ring-2 focus-visible:ring-[#0052FF] ${
                pathname === '/settings'
                  ? 'bg-[#141414] border-[#0052FF] text-[#0052FF]'
                  : 'bg-[#1E1E1E] hover:bg-[#141414] border-[#27272A] hover:border-[#0052FF] text-[#FAFAFA]'
              }`}
              title="Open settings and AI model"
            >
              <Sliders className="w-3.5 h-3.5 text-[#71717A]" />
            </Link>

            {/* Cart Button */}
            <button
              aria-label={`Shopping Cart with ${totalCartCount} items`}
              onClick={handleCartClick}
              className="h-9 blade-btn-primary flex items-center gap-1.5 text-xs px-3 rounded-md cursor-pointer shrink-0 focus:outline-none focus-visible:ring-2 focus-visible:ring-[#0052FF]"
            >
              <ShoppingCart className="w-3.5 h-3.5" />
              <span className="hidden sm:inline lg:hidden 2xl:inline">Cart</span>
              {totalCartCount > 0 && (
                <span className="px-1.5 py-0.2 rounded-full bg-[#0035A8] text-white text-[10px] font-mono font-bold tabular-nums">
                  {totalCartCount}
                </span>
              )}
            </button>

            {/* Mobile Hamburger Toggle Button */}
            <button
              aria-label={isMobileMenuOpen ? 'Close navigation menu' : 'Open navigation menu'}
              aria-expanded={isMobileMenuOpen}
              aria-controls="mobile-nav-menu"
              className="h-9 w-9 lg:hidden inline-flex items-center justify-center rounded-md bg-[#1E1E1E] border border-[#27272A] hover:border-[#0052FF] text-[#FAFAFA] hover:text-blade-primary-accent transition-colors cursor-pointer shrink-0 focus:outline-none focus-visible:ring-2 focus-visible:ring-[#0052FF]"
              onClick={() => setIsMobileMenuOpen(!isMobileMenuOpen)}
            >
              {isMobileMenuOpen ? <X className="w-5 h-5 sm:w-6 sm:h-6" /> : <Menu className="w-5 h-5 sm:w-6 sm:h-6" />}
            </button>
          </div>
        </div>

        {/* Accessible Mobile Navigation Drawer */}
        <MobileNavDrawer
          isOpen={isMobileMenuOpen}
          onClose={() => setIsMobileMenuOpen(false)}
          pathname={pathname}
          onOpenTelemetry={() => setIsTelemetryOpen(true)}
          isDebugMode={isDebugMode}
        />
      </header>

      {/* Slide-out Live Agent Telemetry Drawer */}
      <LiveAgentTelemetryDrawer
        isOpen={isTelemetryOpen}
        onClose={() => setIsTelemetryOpen(false)}
      />
    </>
  );
};
