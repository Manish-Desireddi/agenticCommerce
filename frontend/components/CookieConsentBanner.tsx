'use client';

import React, { useState, useEffect } from 'react';
import Link from 'next/link';
import { Cookie, ShieldCheck, X, Check, SlidersHorizontal } from 'lucide-react';
import { getCookieConsent, saveCookieConsent, saveDetailedConsent, getOrSetVisitorId } from '@/utils/analytics';

export const CookieConsentBanner: React.FC = () => {
  const [visible, setVisible] = useState(false);
  const [showDetails, setShowDetails] = useState(false);
  // First visit: a strip in the page flow, because an overlay at the bottom hid the chat box pinned there.
  // Reopened from the footer: an overlay, since the strip's place at the top would be off screen.
  const [isOverlay, setIsOverlay] = useState(false);
  const [analyticsAllowed, setAnalyticsAllowed] = useState(true);
  const [personalizationAllowed, setPersonalizationAllowed] = useState(true);

  useEffect(() => {
    // Only show if user has not yet made a choice
    if (!getCookieConsent()) setVisible(true);
  }, []);

  useEffect(() => {
    if (typeof window === 'undefined') return;
    const handleOpen = () => {
      const consent = getCookieConsent();
      if (consent) {
        setAnalyticsAllowed(consent.analytics ?? false);
        setPersonalizationAllowed(consent.personalization ?? false);
      }
      setIsOverlay(true);
      setVisible(true);
      setShowDetails(true);
    };
    window.addEventListener('open_cookie_preferences', handleOpen);
    return () => window.removeEventListener('open_cookie_preferences', handleOpen);
  }, []);

  const handleAcceptAll = () => {
    setAnalyticsAllowed(true);
    setPersonalizationAllowed(true);
    getOrSetVisitorId();
    saveCookieConsent(true);
    setVisible(false);
  };

  const handleDeclineAll = () => {
    setAnalyticsAllowed(false);
    setPersonalizationAllowed(false);
    saveCookieConsent(false);
    setVisible(false);
  };

  const handleSaveCustom = () => {
    getOrSetVisitorId();
    saveCookieConsent(true);
    saveDetailedConsent({
      analytics: analyticsAllowed,
      personalization: personalizationAllowed,
    });
    setVisible(false);
  };

  if (!visible) return null;

  return (
    <div
      role="region"
      aria-label="Cookie Consent Preferences"
      className={isOverlay
        ? 'fixed bottom-[max(0.5rem,env(safe-area-inset-bottom))] left-2 right-2 sm:bottom-4 sm:left-4 sm:right-4 md:left-auto md:right-4 md:max-w-lg z-50 animate-in fade-in slide-in-from-bottom-4 duration-300'
        : 'w-full bg-blade-surface border-b border-blade-border'}
    >
      <div className={isOverlay
        ? 'blade-card p-3 sm:p-5 max-h-[60dvh] sm:max-h-[85dvh] overflow-y-auto bg-blade-surface text-blade-high-contrast border border-blade-border flex flex-col gap-4'
        : `w-full max-w-[94vw] 2xl:max-w-[1680px] mx-auto px-4 sm:px-8 lg:px-12 py-3 text-blade-high-contrast flex flex-col gap-3 ${showDetails ? '' : 'lg:flex-row lg:items-center lg:justify-between lg:gap-8'}`}
      >
        {isOverlay && <div className="flex items-start justify-between gap-3">
          <div className="flex items-center gap-2.5">
            <div className="hidden sm:block p-2 rounded-lg bg-[#1E1E1E] text-blade-primary-accent">
              <Cookie className="w-5 h-5" />
            </div>
            <div>
              <h3 className="text-sm font-bold text-blade-high-contrast">Cookie & Privacy Preferences</h3>
              <p className="hidden sm:block text-[11px] text-blade-muted">GDPR & DPDP Act (2023) Compliance</p>
            </div>
          </div>
          <button
            onClick={handleDeclineAll}
            aria-label="Dismiss cookie notice"
            className="p-2 min-h-[38px] min-w-[38px] inline-flex items-center justify-center rounded text-blade-muted hover:text-blade-high-contrast transition-colors cursor-pointer"
          >
            <X className="w-4 h-4" />
          </button>
        </div>}

        <p className="text-[11px] sm:text-xs text-blade-text-secondary leading-snug sm:leading-relaxed">
          We use strictly essential cookies for secure transactions and optional anonymized telemetry to improve the shopping experience. We never sell your personal data.
          Review our{' '}
          <Link href="/privacy" className="text-blade-primary-accent underline underline-offset-2 hover:opacity-80">
            Privacy Policy
          </Link>{' '}
          and{' '}
          <Link href="/terms" className="text-blade-primary-accent underline underline-offset-2 hover:opacity-80">
            Terms of Service
          </Link>.
        </p>

        {showDetails && (
          <div className="space-y-2.5 pt-2 border-t border-blade-border text-xs">
            <div className="flex items-center justify-between p-2.5 rounded-lg bg-blade-interactive-surface border border-blade-border">
              <div>
                <span className="font-semibold text-blade-high-contrast block">Essential Cookies</span>
                <span className="text-[11px] text-blade-muted">Required for core session auth and Razorpay checkout security.</span>
              </div>
              <span className="text-[10px] uppercase font-bold text-white bg-[#059669] px-2 py-0.5 rounded border border-transparent">
                Always Active
              </span>
            </div>

            <label className="flex items-center justify-between p-2.5 rounded-lg bg-blade-interactive-surface border border-blade-border cursor-pointer hover:bg-blade-surface transition-colors">
              <div>
                <span className="font-semibold text-blade-high-contrast block">Performance & Analytics</span>
                <span className="text-[11px] text-blade-muted">Anonymized latency and error tracking to improve system uptime.</span>
              </div>
              <input
                type="checkbox"
                checked={analyticsAllowed}
                onChange={(e) => setAnalyticsAllowed(e.target.checked)}
                className="w-4 h-4 rounded text-blade-primary-accent focus:ring-blade-primary-accent cursor-pointer"
              />
            </label>

            <label className="flex items-center justify-between p-2.5 rounded-lg bg-blade-interactive-surface border border-blade-border cursor-pointer hover:bg-blade-surface transition-colors">
              <div>
                <span className="font-semibold text-blade-high-contrast block">Personalisation and preferences</span>
                <span className="text-[11px] text-blade-muted">Retains negotiated prices and session context across agent interactions.</span>
              </div>
              <input
                type="checkbox"
                checked={personalizationAllowed}
                onChange={(e) => setPersonalizationAllowed(e.target.checked)}
                className="w-4 h-4 rounded text-blade-primary-accent focus:ring-blade-primary-accent cursor-pointer"
              />
            </label>
          </div>
        )}

        <div className={`flex flex-wrap items-center justify-between gap-2 shrink-0 ${isOverlay || showDetails ? 'pt-2 border-t border-blade-border' : ''} [&_button]:min-h-[44px] sm:[&_button]:min-h-0`}>
          <button
            type="button"
            onClick={() => setShowDetails(!showDetails)}
            className="flex items-center gap-1.5 text-xs text-blade-muted hover:text-blade-high-contrast transition-colors font-medium"
          >
            <SlidersHorizontal className="w-3.5 h-3.5" />
            <span>{showDetails ? 'Hide Options' : 'Customize'}</span>
          </button>

          <div className="flex flex-wrap items-center gap-2">
            <button
              onClick={handleDeclineAll}
              className="px-3 py-1.5 rounded-lg border border-blade-border text-xs font-bold text-blade-high-contrast hover:bg-blade-interactive-surface transition-colors cursor-pointer"
            >
              Decline All
            </button>
            {showDetails ? (
              <>
                <button
                  onClick={handleAcceptAll}
                  className="px-3 py-1.5 rounded-lg border border-blade-border text-xs font-bold text-blade-high-contrast hover:bg-blade-interactive-surface transition-colors cursor-pointer"
                >
                  Accept All
                </button>
                <button
                  onClick={handleSaveCustom}
                  className="px-3.5 py-1.5 rounded-lg bg-blade-primary-accent hover:bg-blade-primary-accent-hover text-white text-xs font-bold transition-all flex items-center gap-1.5 cursor-pointer"
                >
                  <Check className="w-3.5 h-3.5" />
                  Save Preferences
                </button>
              </>
            ) : (
              <button
                onClick={handleAcceptAll}
                className="px-4 py-1.5 rounded-lg bg-blade-primary-accent hover:bg-blade-primary-accent-hover text-white text-xs font-bold transition-all flex items-center gap-1.5 cursor-pointer"
              >
                <ShieldCheck className="w-3.5 h-3.5" />
                Accept All
              </button>
            )}
          </div>
        </div>
      </div>
    </div>
  );
};
