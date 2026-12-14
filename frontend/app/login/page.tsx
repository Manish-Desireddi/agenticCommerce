'use client';

import React, { useState, useEffect } from 'react';
import { useRouter } from 'next/navigation';
import { useAuth, UserRole } from '@/context/AuthContext';
import { ShieldCheck, User, ArrowRight, Lock, Mail, Loader2 } from 'lucide-react';
import { toast } from 'sonner';

export default function LoginPage() {
  const router = useRouter();
  const { user, loginAsGuest, loginWithPassword, signUpWithPassword, isLoading } = useAuth();

  const [mode, setMode] = useState<'signin' | 'signup'>('signin');
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [confirmPassword, setConfirmPassword] = useState('');
  const [acceptedTerms, setAcceptedTerms] = useState(false);
  const [role, setRole] = useState<UserRole>('shopper');
  const [isSubmitting, setIsSubmitting] = useState(false);

  // A signed-in account has nothing to do on the sign-in page; guests may still upgrade to a real account here.
  useEffect(() => {
    if (user && !String(user.id || '').startsWith('usr_guest_')) router.replace('/');
  }, [user, router]);

  const handleGuestLogin = async () => {
    setIsSubmitting(true);
    try {
      const ok = await loginAsGuest();
      if (ok) {
        router.push('/');
      }
    } catch (err: any) {
      toast.error(err.message || 'Guest authentication failed');
    } finally {
      setIsSubmitting(false);
    }
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!email || !password) {
      toast.error('Please enter email and password');
      return;
    }
    if (mode === 'signup') {
      if (password.length < 8 || !/[A-Za-z]/.test(password) || !/\d/.test(password)) {
        toast.error('Use at least 8 characters with a letter and a number.');
        return;
      }
      if (password !== confirmPassword) {
        toast.error('The two passwords do not match.');
        return;
      }
      if (!acceptedTerms) {
        toast.error('Please accept the Terms and Privacy Policy to create an account.');
        return;
      }
    }

    setIsSubmitting(true);
    try {
      if (mode === 'signin') {
        const res = await loginWithPassword(email, password);
        if (res.success) {
          router.push('/');
        } else {
          toast.error(res.error ? `Login failed: ${res.error}` : 'Login failed (HTTP 401): Please verify credentials.');
        }
      } else {
        const res = await signUpWithPassword(email, password, 'shopper');
        if (res.success) {
          router.push('/');
        } else {
          toast.error(res.error ? `Registration failed: ${res.error}` : 'Registration failed: Unable to register tenant.');
        }
      }
    } catch (err: any) {
      toast.error(err.message || 'Authentication failed');
    } finally {
      setIsSubmitting(false);
    }
  };

  return (
    <div className="min-h-[85vh] flex items-center justify-center p-4 sm:p-6 lg:p-8 bg-blade-canvas-bg text-blade-text-primary font-sans">
      <div className="w-full max-w-md bg-[#141414] border border-[#27272A] rounded-[8px] p-6 sm:p-8 relative overflow-hidden">
        <div className="text-center mb-8 relative z-10">
          <div className="inline-flex items-center gap-2 px-3 py-1 rounded-full bg-[#1E1E1E] border border-[#0052FF] text-xs font-mono text-blade-primary-accent mb-4">
            <ShieldCheck className="w-3.5 h-3.5" />
            <span>Supabase Auth & Multi-Tenant RBAC</span>
          </div>
          <h1 className="text-2xl sm:text-3xl font-black tracking-tight text-blade-text-primary">
            {mode === 'signin' ? 'Sign In' : 'Create Account'}
          </h1>
          <p className="text-xs text-blade-text-muted mt-2 font-mono">
            {mode === 'signin'
              ? 'Authenticate to isolate per-user cart, orders, and telemetry.'
              : 'Register your tenant credentials with granular RBAC permissions.'}
          </p>
        </div>

        {/* Guest Shopper Quick Access */}
        <div className="mb-6 pb-6 border-b border-[#27272A] relative z-10">
          <p className="text-[11px] font-mono uppercase tracking-wider text-blade-text-muted mb-3 flex items-center gap-1.5">
            <ShieldCheck className="w-3.5 h-3.5 text-blade-primary-accent" /> Instant Anonymous Access
          </p>
          <div className="w-full">
            <button
              type="button"
              onClick={handleGuestLogin}
              disabled={isSubmitting || isLoading}
              className="w-full flex items-center justify-between p-3.5 rounded-xl bg-[#1E1E1E] hover:bg-[#141414] border border-[#27272A] hover:border-[#0052FF] transition-all text-left group cursor-pointer"
            >
              <div className="flex items-center gap-3">
                <span className="p-2 rounded-lg bg-[#0052FF] text-white font-bold border-transparent group-hover:scale-110 transition-transform">
                  <User className="w-5 h-5" />
                </span>
                <div>
                  <span className="text-xs font-bold text-blade-text-primary group-hover:text-blade-primary-accent transition-colors block">
                    Continue as Guest Shopper
                  </span>
                  <span className="text-[10px] text-blade-text-muted font-mono">
                    Instant verified token &bull; Autonomous cart &amp; browsing
                  </span>
                </div>
              </div>
              <ArrowRight className="w-4 h-4 text-blade-text-muted group-hover:text-blade-primary-accent transition-colors" />
            </button>
          </div>
        </div>

        {/* Email & Password Form */}
        <form onSubmit={handleSubmit} className="space-y-4 relative z-10">
          <div>
            <label htmlFor="login-email" className="block text-xs font-mono text-blade-text-secondary uppercase tracking-wider mb-1.5">
              Email Address
            </label>
            <div className="relative">
              <Mail className="w-4 h-4 absolute left-3.5 top-1/2 -translate-y-1/2 text-blade-text-muted" />
              <input
                id="login-email"
                type="email"
                autoComplete="email"
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                placeholder="name@example.com"
                required
                className="w-full pl-10 pr-4 py-2.5 bg-[#1E1E1E] border border-[#27272A] rounded-xl text-sm text-blade-text-primary placeholder:text-blade-text-muted focus:outline-none focus:border-blade-primary-accent focus:ring-1 focus:ring-blade-primary-accent transition-colors"
              />
            </div>
          </div>

          <div>
            <label htmlFor="login-password" className="block text-xs font-mono text-blade-text-secondary uppercase tracking-wider mb-1.5">
              Password
            </label>
            <div className="relative">
              <Lock className="w-4 h-4 absolute left-3.5 top-1/2 -translate-y-1/2 text-blade-text-muted" />
              <input
                id="login-password"
                type="password"
                autoComplete={mode === 'signin' ? 'current-password' : 'new-password'}
                minLength={mode === 'signup' ? 8 : undefined}
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                placeholder="••••••••••••"
                required
                className="w-full pl-10 pr-4 py-2.5 bg-[#1E1E1E] border border-[#27272A] rounded-xl text-sm text-blade-text-primary placeholder:text-blade-text-muted focus:outline-none focus:border-blade-primary-accent focus:ring-1 focus:ring-blade-primary-accent transition-colors"
              />
            </div>
          </div>

          {mode === 'signup' && (
            <>
              <div>
                <label htmlFor="login-confirm" className="block text-xs font-mono text-blade-text-secondary uppercase tracking-wider mb-1.5">
                  Confirm Password
                </label>
                <input
                  id="login-confirm"
                  type="password"
                  autoComplete="new-password"
                  value={confirmPassword}
                  onChange={(e) => setConfirmPassword(e.target.value)}
                  required
                  className="w-full px-4 py-2.5 bg-[#1E1E1E] border border-[#27272A] rounded-xl text-sm text-blade-text-primary focus:outline-none focus:border-blade-primary-accent focus:ring-1 focus:ring-blade-primary-accent transition-colors"
                />
                <p className="mt-1 text-[11px] text-blade-text-muted">At least 8 characters, with a letter and a number.</p>
              </div>
              <label className="flex items-start gap-2 text-xs text-blade-text-secondary cursor-pointer">
                <input
                  type="checkbox"
                  checked={acceptedTerms}
                  onChange={(e) => setAcceptedTerms(e.target.checked)}
                  className="mt-0.5 accent-[#0052FF] w-4 h-4"
                />
                <span>
                  I agree to the <a href="/terms" className="underline text-blade-primary-accent">Terms</a> and{' '}
                  <a href="/privacy" className="underline text-blade-primary-accent">Privacy Policy</a>. This is a demo
                  storefront; no real orders or payments are made.
                </span>
              </label>
            </>
          )}

          <button
            type="submit"
            disabled={isSubmitting || isLoading}
            className="w-full mt-2 py-3 px-4 rounded-xl blade-btn-primary font-bold text-sm flex items-center justify-center gap-2 hover:scale-[1.01] active:scale-[0.99] transition-all disabled:opacity-50"
          >
            {isSubmitting ? (
              <Loader2 className="w-4 h-4 animate-spin" />
            ) : (
              <>
                <span>{mode === 'signin' ? 'Sign In' : 'Create Account'}</span>
                <ArrowRight className="w-4 h-4" />
              </>
            )}
          </button>
        </form>

        {/* Toggle Sign In / Sign Up */}
        <div className="mt-6 text-center text-xs text-blade-text-muted relative z-10">
          {mode === 'signin' ? (
            <span>
              Don&apos;t have an account?{' '}
              <button
                type="button"
                onClick={() => setMode('signup')}
                className="text-blade-primary-accent font-bold hover:underline"
              >
                Sign Up
              </button>
            </span>
          ) : (
            <span>
              Already registered?{' '}
              <button
                type="button"
                onClick={() => setMode('signin')}
                className="text-blade-primary-accent font-bold hover:underline"
              >
                Sign In
              </button>
            </span>
          )}
        </div>
      </div>
    </div>
  );
}
