'use client';

import { useDialogA11y } from '@/hooks/useDialogA11y';
import React, { useState, useEffect } from 'react';
import { createPortal } from 'react-dom';
import { ShieldX, Lock, KeyRound, ArrowRight, X, AlertTriangle } from 'lucide-react';
import { useConfig } from '@/context/ConfigContext';
import { useAuth } from '@/context/AuthContext';
import { useBodyScrollLock } from '@/hooks/useBodyScrollLock';

export const SecurityModal: React.FC = () => {
  const { securityModal, closeSecurityModal, setIsSettingsOpen } = useConfig();
  const { loginAsDemo } = useAuth();
  const [mounted, setMounted] = useState(false);

  useEffect(() => {
    setMounted(true);
  }, []);

  // The scroll lock and focus trap must follow what is actually rendered. Taking them for a dialog that
  // is suppressed below leaves the page unscrollable behind nothing.
  const suppressedOnRoute =
    securityModal.type === 'session_expired' &&
    typeof window !== 'undefined' &&
    ['/', '/products', '/terms', '/privacy', '/login'].includes(window.location.pathname || '') ||
    (securityModal.type === 'session_expired' &&
      typeof window !== 'undefined' &&
      (window.location.pathname || '').startsWith('/product/'));
  const isVisible = securityModal.isOpen && mounted && !suppressedOnRoute;

  useBodyScrollLock(isVisible);
  const dialogRef = useDialogA11y<HTMLDivElement>(isVisible, closeSecurityModal);

  if (!isVisible || typeof document === 'undefined') return null;

  const isPermission = securityModal.type === 'permission_denied';
  const descLower = (securityModal.description || '').toLowerCase();
  const titleLower = (securityModal.title || '').toLowerCase();

  const isPolicyCap =
    descLower.includes('limit') ||
    descLower.includes('cap') ||
    descLower.includes('gating') ||
    descLower.includes('250000') ||
    descLower.includes('250,000') ||
    descLower.includes('50000') ||
    descLower.includes('50,000') ||
    titleLower.includes('policy') ||
    titleLower.includes('boundary');

  const isRbac = isPermission && !isPolicyCap;

  return createPortal(
    <div
      className="fixed inset-0 z-[200] flex items-center justify-center p-4 overflow-y-auto bg-black/70 backdrop-blur-[2px] animate-in fade-in duration-200"
      onClick={closeSecurityModal}
      role="dialog"
      aria-modal="true"
      aria-label={securityModal.title || 'Security notice'}
      ref={dialogRef}
    >
      <div
        className="w-full max-w-md max-h-[85dvh] sm:max-h-[88dvh] rounded-xl bg-[#141414] border border-[#27272A] p-6 flex flex-col gap-5 relative font-sans overflow-hidden"
        onClick={(e) => e.stopPropagation()}
      >
        {/* Close button */}
        <button
          onClick={closeSecurityModal}
          aria-label="Close security modal"
          className="absolute top-4 right-4 p-1.5 rounded-[4px] text-blade-text-muted hover:text-blade-text-primary hover:bg-[#1E1E1E] transition-colors cursor-pointer"
        >
          <X className="w-4 h-4" />
        </button>

        {/* Icon & Heading */}
        <div className="flex items-start gap-4 pr-6 shrink-0">
          <div
            className={`w-11 h-11 rounded-lg flex items-center justify-center shrink-0 border ${
              isPermission
                ? 'bg-[#1E1E1E] border-[#DC2626] text-[#DC2626]'
                : 'bg-[#1E1E1E] border-[#D97706] text-[#D97706]'
            }`}
          >
            {isPermission ? (
              isRbac ? <ShieldX className="w-6 h-6" /> : <Lock className="w-6 h-6" />
            ) : (
              <KeyRound className="w-6 h-6" />
            )}
          </div>
          <div className="flex-1">
            <h3 className="text-base font-bold text-blade-text-primary font-sans leading-tight">
              {securityModal.title}
            </h3>
            <span className="text-[10px] font-mono text-blade-text-muted uppercase tracking-wider font-semibold block mt-1">
              {isRbac
                ? 'HTTP 403 • Administrative Access Required'
                : isPolicyCap
                ? 'HTTP 403 • ₹2,50,000 Transaction Policy Bound'
                : 'HTTP 401 • Session Authentication Required'}
            </span>
          </div>
        </div>

        {/* Scrollable Body */}
        <div className="flex-1 overflow-y-auto overscroll-contain space-y-4">
          {/* Explanation */}
          <div className="p-3.5 rounded-lg bg-[#1E1E1E] border border-[#27272A] text-xs text-blade-text-primary leading-relaxed font-sans">
            {securityModal.description}
          </div>

          {/* Dynamic Context Hint */}
          {isRbac ? (
            <div className="flex items-start gap-2 text-xs text-[#FAFAFA] font-mono bg-[#1E1E1E] p-2.5 rounded-lg border border-[#DC2626]">
              <AlertTriangle className="w-4 h-4 shrink-0 mt-0.5 text-[#DC2626]" />
              <span>
                Role-Based Access Control: This endpoint requires administrative privileges.
              </span>
            </div>
          ) : isPolicyCap ? (
            <div className="flex items-start gap-2 text-xs text-[#FAFAFA] font-mono bg-[#1E1E1E] p-2.5 rounded-lg border border-[#D97706]">
              <AlertTriangle className="w-4 h-4 shrink-0 mt-0.5 text-[#D97706]" />
              <span>
                Tip: You can adjust the single transaction limit (default ₹2,50,000) and daily spend caps in the <strong className="text-blade-text-primary">Settings</strong> panel.
              </span>
            </div>
          ) : (
            <div className="flex items-start gap-2 text-xs text-[#0052FF] font-mono bg-[#1E1E1E] p-2.5 rounded-lg border border-[#27272A]">
              <KeyRound className="w-4 h-4 shrink-0 mt-0.5" />
              <span>
                Active authentication session is required to dispatch queries to the Agentic Commerce API gateway.
              </span>
            </div>
          )}
        </div>

        {/* Actions */}
        <div className="flex items-center justify-end gap-3 pt-2 border-t border-[#27272A] shrink-0">
          <button
            onClick={closeSecurityModal}
            className="blade-btn-secondary text-xs py-2 px-3 cursor-pointer"
          >
            Dismiss
          </button>
          {isRbac ? (
            <button
              onClick={closeSecurityModal}
              className="blade-btn-primary flex items-center gap-2 text-xs py-2 px-4 cursor-pointer"
            >
              <span>Acknowledge Policy</span>
            </button>
          ) : isPolicyCap ? (
            <button
              onClick={() => {
                closeSecurityModal();
                if (typeof window !== 'undefined') {
                  window.location.href = '/settings';
                }
              }}
              className="blade-btn-primary flex items-center gap-2 text-xs py-2 px-4 cursor-pointer"
            >
              <span>Adjust Policy Limits</span>
              <ArrowRight className="w-3.5 h-3.5" />
            </button>
          ) : (
            <button
              onClick={async () => {
                closeSecurityModal();
                if (typeof window !== 'undefined') {
                  if (loginAsDemo) {
                    await loginAsDemo('shopper');
                  } else {
                    window.location.href = '/login';
                  }
                }
              }}
              className="blade-btn-primary flex items-center gap-2 text-xs py-2 px-4 cursor-pointer"
            >
              <span>Re-Authenticate Session</span>
              <ArrowRight className="w-3.5 h-3.5" />
            </button>
          )}
        </div>
      </div>
    </div>,
    document.body
  );
};
