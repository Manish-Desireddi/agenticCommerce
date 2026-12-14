'use client';

import React, { useState, useEffect } from 'react';
import Link from 'next/link';
import {
  User,
  ShieldCheck,
  Key,
  MapPin,
  Phone,
  Mail,
  Award,
  Sliders,
  Save,
  CheckCircle2,
  AlertCircle,
  Loader2,
  Lock,
  CreditCard,
  Wallet,
} from 'lucide-react';
import { BreadcrumbNav } from '@/components/BreadcrumbNav';
import { PageBanner } from '@/components/PageBanner';
import { authFetch } from '@/utils/apiConfig';
import { useAuth } from '@/context/AuthContext';
import { useConfig } from '@/context/ConfigContext';
import { toast } from 'sonner';

interface ProfileData {
  user_id: string;
  email: string;
  role: string;
  tier: string;
  full_name: string;
  phone: string;
  shipping_address: string;
  loyalty_tier: string;
  verified_loyalty_tier?: string;
  cumulative_spend_inr?: number;
  next_tier?: string | null;
  spend_to_next_tier_inr?: number;
  openrouter_api_key_configured: boolean;
  single_limit_inr: number;
  daily_cap_inr: number;
  store_credit_balance_inr?: number;
}

export default function ProfilePage() {
  const { user, loginAsGuest } = useAuth();
  const [mandates, setMandates] = useState<any[]>([]);
  const { setSingleLimitInr, setDailyCapInr } = useConfig();
  const [profile, setProfile] = useState<ProfileData | null>(null);
  const [isLoading, setIsLoading] = useState(true);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [isSaving, setIsSaving] = useState(false);

  // Form states
  const [fullName, setFullName] = useState(user?.full_name || 'Agentic Shopper');
  const [phone, setPhone] = useState('');
  const [shippingAddress, setShippingAddress] = useState('');
  const [openRouterKey, setOpenRouterKey] = useState('');
  const [singleLimit, setSingleLimit] = useState<number>(50000);
  const [dailyCap, setDailyCap] = useState<number>(100000);

  const fetchProfile = async () => {
    setIsLoading(true);
    const token =
      (typeof window !== 'undefined' ? (
        localStorage.getItem('access_token') ||
        localStorage.getItem('agentic_auth_token') ||
        localStorage.getItem('sb-access-token')
      ) : null);

    if (!token && !user) {
      setIsLoading(false);
      return;
    }

    setLoadError(null);
    try {
      const res = await authFetch('/auth/profile');
      if (res.ok) {
        const raw = await res.json();
        const data: ProfileData = {
          user_id: raw.user_id || user?.id || '',
          email: raw.email || user?.email || '',
          role: raw.role || user?.role || 'shopper',
          tier: raw.tier || 'standard',
          full_name: raw.full_name || user?.full_name || 'Agentic Shopper',
          phone: raw.phone || '',
          shipping_address: raw.shipping_address || '',
          loyalty_tier: raw.loyalty_tier || 'BRONZE',
          verified_loyalty_tier: raw.verified_loyalty_tier,
          cumulative_spend_inr: Number(raw.cumulative_spend_inr ?? raw.total_spend_inr ?? 0),
          next_tier: raw.next_tier,
          spend_to_next_tier_inr: Number(raw.spend_to_next_tier_inr ?? 0),
          openrouter_api_key_configured: Boolean(raw.openrouter_api_key_configured),
          single_limit_inr: Number(raw.single_limit_inr ?? 50000),
          daily_cap_inr: Number(raw.daily_cap_inr ?? 100000),
          store_credit_balance_inr: Number(raw.store_credit_balance_inr ?? 0),
        };
        setProfile(data);
        setFullName(data.full_name);
        setPhone(data.phone);
        setShippingAddress(data.shipping_address);
        setSingleLimit(data.single_limit_inr);
        setDailyCap(data.daily_cap_inr);
        setSingleLimitInr(data.single_limit_inr);
        setDailyCapInr(data.daily_cap_inr);
      } else {
        setLoadError(res.status === 429 ? 'The server is busy. Please retry in a moment.' : `Could not load your profile (HTTP ${res.status}).`);
        if (user) setFullName(user.full_name || 'Agentic Shopper');
      }

      // Guard mandates hydration
      try {
        const manRes = await authFetch('/commerce/mandates');
        if (manRes.ok) {
          const manData = await manRes.json();
          const list = Array.isArray(manData) ? manData : Array.isArray(manData?.mandates) ? manData.mandates : [];
          setMandates(list);
        }
      } catch {
        setMandates([]);
      }
    } catch (err) {
      console.warn('[ProfilePage] Failed to fetch profile:', err);
      setLoadError('Could not reach the server. Check your connection and retry.');
    } finally {
      setIsLoading(false);
    }
  };

  useEffect(() => {
    fetchProfile();
  }, [user]);

  const handleSave = async (e: React.FormEvent) => {
    e.preventDefault();
    setIsSaving(true);
    try {
      const payload: Record<string, any> = {
        full_name: fullName.trim() || user?.full_name || 'Agentic Shopper',
        phone: phone.trim(),
        shipping_address: shippingAddress.trim() || '',
        single_limit_inr: Number(singleLimit) || 50000,
        daily_cap_inr: Number(dailyCap) || 100000,
      };
      if (openRouterKey.trim()) {
        payload.openrouter_api_key = openRouterKey.trim();
      }

      const res = await authFetch('/auth/profile', {
        method: 'PUT',
        body: JSON.stringify(payload),
      });

      if (res.ok) {
        const updated: ProfileData = await res.json();
        setProfile(updated);
        setSingleLimitInr(updated.single_limit_inr);
        setDailyCapInr(updated.daily_cap_inr);
        setOpenRouterKey('');
        toast.success('Standing mandate preferences persisted to database ledger.');
      } else {
        const errData = await res.json().catch(() => ({}));
        toast.error(errData.detail || 'Failed to update profile.');
      }
    } catch (err: any) {
      toast.error(err.message || 'Network error updating profile.');
    } finally {
      setIsSaving(false);
    }
  };

  const currentTier = (profile?.verified_loyalty_tier || profile?.loyalty_tier || 'BRONZE').toUpperCase();
  const cumulativeSpend = Number(profile?.cumulative_spend_inr ?? 0);
  const nextTier = profile?.next_tier;
  const neededSpend = Number(profile?.spend_to_next_tier_inr ?? 0);

  let progressPercent = 100;
  if (currentTier === 'BRONZE') {
    progressPercent = Math.min(100, Math.round((cumulativeSpend / 10000) * 100));
  } else if (currentTier === 'SILVER') {
    progressPercent = Math.min(100, Math.round(((cumulativeSpend - 10000) / 15000) * 100));
  } else if (currentTier === 'GOLD') {
    progressPercent = Math.min(100, Math.round(((cumulativeSpend - 25000) / 25000) * 100));
  }

  return (
    <div className="w-full max-w-[94vw] 2xl:max-w-[1680px] mx-auto px-4 sm:px-8 lg:px-12 py-6 space-y-6 font-sans">
      <BreadcrumbNav items={[{ label: 'User Profile' }]} />

      <PageBanner
        title="Profile & Spending Limits"
        description="Manage your identity, loyalty tier, spend caps for recurring orders, and your OpenRouter key."
        badgeText="Account Governance"
        BadgeIcon={User}
      />

      {!user && !profile && !isLoading ? (
        <div className="bg-[#141414] border border-[#27272A] rounded-xl p-8 sm:p-12 text-center max-w-xl mx-auto space-y-4 font-sans">
          <div className="w-12 h-12 rounded-xl bg-[#1E1E1E] border border-[#27272A] flex items-center justify-center text-blade-primary-accent mx-auto">
            <Lock className="w-6 h-6 text-[#0052FF]" />
          </div>
          <h2 className="text-xl font-bold text-blade-text-primary">Authenticated Session Required</h2>
          <p className="text-xs text-blade-text-muted leading-relaxed">
            Sign in to view your verified loyalty tier, manage recurring-order spend caps, and add your OpenRouter key.
          </p>
          <div className="pt-2 flex flex-col sm:flex-row gap-3 justify-center">
            <button
              type="button"
              onClick={() => loginAsGuest()}
              className="blade-btn-primary px-6 py-2.5 text-xs font-bold cursor-pointer"
            >
              Continue as Guest Shopper
            </button>
            <Link
              href="/login"
              className="px-6 py-2.5 text-xs font-bold bg-[#1E1E1E] hover:bg-[#141414] border border-[#27272A] rounded-lg text-blade-text-primary transition-colors cursor-pointer text-center"
            >
              Sign In with Email
            </Link>
          </div>
        </div>
      ) : isLoading ? (
        <div className="grid grid-cols-1 md:grid-cols-2 gap-6">
          <div className="bg-[#141414] border border-[#27272A] rounded-xl p-5 sm:p-6 space-y-4">
            <div className="skeleton-shimmer h-5 w-36 rounded-[4px]" />
            <div className="space-y-3">
              <div className="skeleton-shimmer h-9 w-full rounded-[4px]" />
              <div className="skeleton-shimmer h-9 w-full rounded-[4px]" />
              <div className="skeleton-shimmer h-9 w-full rounded-[4px]" />
              <div className="skeleton-shimmer h-16 w-full rounded-[4px]" />
            </div>
          </div>
          <div className="bg-[#141414] border border-[#27272A] rounded-xl p-5 sm:p-6 space-y-4">
            <div className="skeleton-shimmer h-5 w-44 rounded-[4px]" />
            <div className="space-y-4">
              <div className="skeleton-shimmer h-12 w-full rounded-[4px]" />
              <div className="skeleton-shimmer h-12 w-full rounded-[4px]" />
              <div className="skeleton-shimmer h-10 w-full rounded-[4px]" />
            </div>
          </div>
        </div>
      ) : (
        <form onSubmit={handleSave} className="space-y-6">
          {loadError && (
            <div role="alert" className="flex items-center justify-between gap-3 rounded-lg border border-[#DC2626] bg-[#1E1E1E] px-4 py-3 text-xs text-[#FAFAFA]">
              <span>{loadError} Saved values below may be out of date.</span>
              <button type="button" onClick={() => { setIsLoading(true); fetchProfile(); }} className="shrink-0 rounded-md border border-[#27272A] bg-[#141414] px-3 py-1.5 font-semibold hover:bg-[#262626] cursor-pointer">
                Retry
              </button>
            </div>
          )}
          <div className="grid grid-cols-1 md:grid-cols-2 gap-6">
            {/* Identity & Contact Card */}
            <div className="bg-[#141414] border border-[#27272A] rounded-xl p-5 sm:p-6 space-y-4">
              <div className="flex items-center gap-2 border-b border-[#27272A] pb-3">
                <User className="w-4 h-4 text-blade-primary-accent" />
                <h3 className="text-sm font-bold text-blade-text-primary uppercase tracking-wider">
                  Personal Identity
                </h3>
              </div>

              <div className="space-y-3">
                <div>
                  <label className="block text-xs font-semibold text-blade-text-muted mb-1">Full Legal Name</label>
                  <input
                    type="text"
                    value={fullName}
                    onChange={(e) => setFullName(e.target.value)}
                    className="blade-input w-full"
                    placeholder="e.g. Manish Kumar"
                  />
                </div>

                <div>
                  <label className="block text-xs font-semibold text-blade-text-muted mb-1">Email Address</label>
                  <div className="flex items-center gap-2 px-3 py-2 bg-[#1E1E1E] border border-[#27272A] rounded-[4px] text-xs font-mono text-blade-text-primary">
                    <Mail className="w-3.5 h-3.5 text-blade-text-muted" />
                    <span>
                      {(() => {
                        const email = profile?.email || user?.email || '';
                        if (!email || email.endsWith('@guest.agentic-commerce.internal') || user?.id?.startsWith('usr_guest_')) {
                          return 'Guest Session (No email linked)';
                        }
                        return email;
                      })()}
                    </span>
                  </div>
                </div>

                <div>
                  <label className="block text-xs font-semibold text-blade-text-muted mb-1">Phone Number</label>
                  <div className="relative">
                    <input
                      type="text"
                      value={phone}
                      onChange={(e) => setPhone(e.target.value)}
                      className="blade-input w-full pl-10"
                      placeholder="Add phone number"
                    />
                    <Phone className="w-3.5 h-3.5 text-blade-text-muted absolute left-3 top-3 pointer-events-none" />
                  </div>
                </div>

                <div>
                  <label className="block text-xs font-semibold text-blade-text-muted mb-1">Default Shipping Address</label>
                  <div className="relative">
                    <textarea
                      value={shippingAddress}
                      onChange={(e) => setShippingAddress(e.target.value)}
                      className="blade-input w-full pl-10 min-h-[70px] resize-none"
                      placeholder="Add delivery address"
                    />
                    <MapPin className="w-3.5 h-3.5 text-blade-text-muted absolute left-3 top-3 pointer-events-none" />
                  </div>
                </div>

                {/* Verified Loyalty Card */}
                <div className="pt-3 border-t border-[#27272A] space-y-2">
                  <div className="flex items-center justify-between">
                    <span className="text-xs font-semibold text-blade-text-muted flex items-center gap-1.5">
                      <Award className="w-3.5 h-3.5 text-amber-500" />
                      Verified Loyalty Tier
                    </span>
                    <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded text-[11px] font-mono font-bold uppercase bg-[#D97706] text-white font-bold border-transparent">
                      <ShieldCheck className="w-3 h-3 text-emerald-400" />
                      {currentTier}
                    </span>
                  </div>

                  <div className="p-3 bg-[#1E1E1E] rounded-[4px] border border-[#27272A] space-y-2">
                    <div className="flex items-center justify-between text-xs">
                      <span className="text-blade-text-muted">Cumulative Paid Spend:</span>
                      <span className="font-mono font-bold text-blade-text-primary">
                        ₹{cumulativeSpend.toLocaleString('en-IN', { minimumFractionDigits: 2 })}
                      </span>
                    </div>

                    <div className="w-full bg-[#0A0A0A] h-2 rounded-full overflow-hidden border border-[#27272A]">
                      <div
                        className="bg-blade-primary-accent h-full transition-all duration-500 rounded-full"
                        style={{ width: `${Math.max(5, progressPercent)}%` }}
                      />
                    </div>

                    <div className="flex items-center justify-between text-[10px] text-blade-text-muted font-mono">
                      <span>{progressPercent}% towards next tier</span>
                      <span>
                        {nextTier ? `₹${neededSpend.toLocaleString('en-IN')} to ${nextTier}` : 'Top Tier Reached'}
                      </span>
                    </div>
                  </div>
                  <p className="text-[10px] text-blade-text-muted">
                    Calculated from your settled orders.
                  </p>
                </div>
              </div>

              {/* Store Credit Wallet Ledger Card */}
              <div className="p-4 bg-[#1E1E1E] rounded-xl border border-[#059669] space-y-2">
                <div className="flex items-center justify-between">
                  <div className="flex items-center gap-2">
                    <Wallet className="w-4 h-4 text-[#059669]" />
                    <span className="text-xs font-bold text-[#FAFAFA] uppercase tracking-wider font-mono">
                      Store Credit Balance
                    </span>
                  </div>
                  <span className="text-[10px] font-mono px-2 py-0.5 rounded bg-[#059669] text-white font-bold border border-transparent">
                    Instant Voucher Ledger
                  </span>
                </div>
                <div className="flex items-baseline justify-between pt-1">
                  <span className="text-2xl font-black text-[#059669] font-mono tabular-nums">
                    ₹{(profile?.store_credit_balance_inr || 0).toLocaleString('en-IN', { minimumFractionDigits: 2 })}
                  </span>
                  <span className="text-[11px] text-[#A1A1AA] font-medium">
                    Available for 1-click checkout & exchanges
                  </span>
                </div>
              </div>
            </div>

            {/* Governance & Autonomous Mandate Card */}
            <div className="bg-[#141414] border border-[#27272A] rounded-xl p-5 sm:p-6 space-y-4">
              <div className="flex items-center gap-2 border-b border-[#27272A] pb-3">
                <Sliders className="w-4 h-4 text-blade-primary-accent" />
                <h3 className="text-sm font-bold text-blade-text-primary uppercase tracking-wider">
                  Recurring order spend caps
                </h3>
              </div>

              <div className="space-y-4">
                <div>
                  <div className="flex justify-between items-center mb-1">
                    <label className="text-xs font-semibold text-blade-text-muted">
                      Single Mandate Auto-Execution Cap
                    </label>
                    <span className="text-xs font-mono font-bold text-blade-text-primary">
                      ₹{singleLimit.toLocaleString('en-IN')}
                    </span>
                  </div>
                  <input
                    type="range"
                    min="5000"
                    max="200000"
                    step="5000"
                    value={singleLimit}
                    onChange={(e) => setSingleLimit(Number(e.target.value))}
                    className="w-full h-1.5 bg-[#27272A] accent-[#0052FF] rounded-lg appearance-none cursor-pointer focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#0052FF]"
                  />
                  <p className="text-[11px] text-blade-text-muted mt-1 leading-relaxed">
                    Transactions exceeding ₹{singleLimit.toLocaleString('en-IN')} pause and trigger cryptographic Human-In-The-Loop (HITL) step-up approval.
                  </p>
                </div>

                <div>
                  <div className="flex justify-between items-center mb-1">
                    <label className="text-xs font-semibold text-blade-text-muted">
                      Daily Cumulative Spend Ceiling
                    </label>
                    <span className="text-xs font-mono font-bold text-blade-text-primary">
                      ₹{dailyCap.toLocaleString('en-IN')}
                    </span>
                  </div>
                  <input
                    type="range"
                    min="20000"
                    max="500000"
                    step="10000"
                    value={dailyCap}
                    onChange={(e) => setDailyCap(Number(e.target.value))}
                    className="w-full h-1.5 bg-[#27272A] accent-[#0052FF] rounded-lg appearance-none cursor-pointer focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#0052FF]"
                  />
                  <p className="text-[11px] text-blade-text-muted mt-1 leading-relaxed">
                    Maximum total spend across checkouts and negotiations in 24 hours.
                  </p>
                </div>

                <div className="pt-2 border-t border-[#27272A]">
                  <label className="block text-xs font-semibold text-blade-text-muted mb-1">
                    Personal OpenRouter Cloud API Key
                  </label>
                  <div className="relative">
                    <input
                      type="password"
                      value={openRouterKey}
                      onChange={(e) => setOpenRouterKey(e.target.value)}
                      className="blade-input w-full pl-10 font-mono text-xs"
                      placeholder={profile?.openrouter_api_key_configured ? '•••••••••••••••• (Configured)' : 'sk-or-v1-...'}
                    />
                    <Key className="w-3.5 h-3.5 text-blade-text-muted absolute left-3 top-3 pointer-events-none" />
                  </div>
                  <p className="text-[11px] text-blade-text-muted mt-1">
                    Scoped strictly to your identity. Never leaked across users or stored in cleartext logs.
                  </p>
                </div>
              </div>
            </div>
          </div>

          {/* Action Footer */}
          <div className="flex items-center justify-between p-4 bg-[#141414] border border-[#27272A] rounded-xl">
            <div className="flex items-center gap-2 text-xs text-blade-text-muted">
              <ShieldCheck className="w-4 h-4 text-emerald-400" />
              <span>Identity authenticated via Supabase JWT with Row-Level Security</span>
            </div>

            <button
              type="submit"
              disabled={isSaving}
              className="blade-btn-primary flex items-center gap-2 px-6 py-2.5 text-xs font-bold cursor-pointer disabled:opacity-50"
            >
              {isSaving ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Save className="w-3.5 h-3.5" />}
              <span>{isSaving ? 'Persisting...' : 'Save Mandate'}</span>
            </button>
          </div>
        </form>
      )}
    </div>
  );
}
