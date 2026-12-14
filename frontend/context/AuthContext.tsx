'use client';

import React, { createContext, useContext, useState, useEffect, ReactNode, useCallback } from 'react';
import { createClient, SupabaseClient } from '@supabase/supabase-js';
import { getApiEndpoint } from '@/utils/apiConfig';
import { toast } from 'sonner';

export type UserRole = 'shopper' | 'merchant_admin';

interface UserProfile {
  id: string;
  email: string;
  role: UserRole;
  tier: string;
  scopes?: string[];
  full_name?: string;
}

interface AuthContextType {
  user: UserProfile | null;
  token: string | null;
  isLoading: boolean;
  isMerchant: boolean;
  loginAsGuest: () => Promise<boolean>;
  loginAsDemo: (role?: UserRole) => Promise<boolean>;
  loginWithPassword: (email: string, pass: string) => Promise<{ success: boolean; error?: string }>;
  signUpWithPassword: (email: string, pass: string, role?: UserRole) => Promise<{ success: boolean; error?: string }>;
  switchRole: (role: UserRole) => Promise<void>;
  logout: () => Promise<void>;
}

const AuthContext = createContext<AuthContextType | undefined>(undefined);

const SUPABASE_URL = process.env.NEXT_PUBLIC_SUPABASE_URL || '';
const SUPABASE_ANON_KEY = process.env.NEXT_PUBLIC_SUPABASE_ANON_KEY || '';

const supabase: SupabaseClient | null =
  SUPABASE_URL && SUPABASE_ANON_KEY && !SUPABASE_URL.includes('placeholder')
    ? createClient(SUPABASE_URL, SUPABASE_ANON_KEY)
    : null;

let guestBootstrapPromise: Promise<{ token: string; profile: UserProfile } | null> | null = null;

export async function bootstrapGuestSession(force: boolean = false): Promise<{ token: string; profile: UserProfile } | null> {
  if (typeof window === 'undefined') return null;
  if (!force && sessionStorage.getItem('explicit_logout') === '1') {
    return null;
  }

  if (guestBootstrapPromise) {
    return guestBootstrapPromise;
  }

  guestBootstrapPromise = (async () => {
    try {
      // The server mints the guest id and a key proving it is ours; a client-made id is never trusted.
      const stableGuestId = localStorage.getItem('agentic_guest_id');
      const guestKey = localStorage.getItem('agentic_guest_key');

      const guestEndpoint = getApiEndpoint('/auth/guest');
      const gRes = await fetch(guestEndpoint, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ guest_id: stableGuestId || undefined, guest_key: guestKey || undefined }),
      });

      if (!gRes.ok) {
        throw new Error(`Guest auth responded with ${gRes.status}`);
      }

      const gData = await gRes.json();
      localStorage.setItem('agentic_guest_id', gData.user_id);
      if (gData.guest_key) localStorage.setItem('agentic_guest_key', gData.guest_key);
      const guestProfile: UserProfile = {
        id: gData.user_id,
        email: gData.email,
        role: 'shopper',
        tier: gData.tier || 'standard',
        full_name: gData.full_name || 'Agentic Shopper',
      };

      localStorage.setItem('agentic_auth_token', gData.access_token);
      localStorage.setItem('sb-access-token', gData.access_token);
      localStorage.setItem('supabase_access_token', gData.access_token);
      localStorage.setItem('access_token', gData.access_token);
      localStorage.setItem('agentic_user_profile', JSON.stringify(guestProfile));
      localStorage.setItem('agentic_user_role', guestProfile.role);
      window.dispatchEvent(new CustomEvent('agentic:auth_changed'));

      return { token: gData.access_token, profile: guestProfile };
    } catch (gErr) {
      console.debug('[AuthContext] Guest bootstrap delayed:', gErr);
      return null;
    } finally {
      guestBootstrapPromise = null;
    }
  })();

  return guestBootstrapPromise;
}

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<UserProfile | null>(null);
  const [token, setToken] = useState<string | null>(null);
  const [isLoading, setIsLoading] = useState<boolean>(true);

  const saveSession = useCallback((authToken: string, profile: UserProfile) => {
    setToken(authToken);
    setUser(profile);
    if (typeof window !== 'undefined') {
      localStorage.setItem('agentic_auth_token', authToken);
      localStorage.setItem('sb-access-token', authToken);
      localStorage.setItem('supabase_access_token', authToken);
      localStorage.setItem('access_token', authToken);
      localStorage.setItem('agentic_user_profile', JSON.stringify(profile));
      localStorage.setItem('agentic_user_role', profile.role);
      window.dispatchEvent(new CustomEvent('agentic:auth_changed'));
    }
  }, []);

  const clearSession = useCallback(() => {
    setToken(null);
    setUser(null);
    if (typeof window !== 'undefined') {
      localStorage.removeItem('agentic_auth_token');
      localStorage.removeItem('sb-access-token');
      localStorage.removeItem('supabase_access_token');
      localStorage.removeItem('access_token');
      localStorage.removeItem('agentic_user_profile');
      localStorage.removeItem('agentic_user_role');
      localStorage.removeItem('agentic_guest_id');
      localStorage.removeItem('agentic_guest_key');
      window.dispatchEvent(new CustomEvent('agentic:auth_changed'));
    }
  }, []);

  // Sync state if auth token changes externally (e.g. from authFetch silent refresh)
  useEffect(() => {
    if (typeof window === 'undefined') return;
    const handleAuthChanged = () => {
      const storedToken =
        localStorage.getItem('agentic_auth_token') ||
        localStorage.getItem('sb-access-token') ||
        localStorage.getItem('supabase_access_token') ||
        localStorage.getItem('access_token');
      const storedProfileStr = localStorage.getItem('agentic_user_profile');
      if (storedToken && storedProfileStr) {
        try {
          const parsed = JSON.parse(storedProfileStr) as UserProfile;
          setToken(storedToken);
          setUser(parsed);
        } catch {
          setToken(storedToken);
        }
      } else if (!storedToken) {
        setToken(null);
        setUser(null);
      }
    };

    window.addEventListener('agentic:auth_changed', handleAuthChanged);
    return () => window.removeEventListener('agentic:auth_changed', handleAuthChanged);
  }, []);

  // Initialize session on mount
  useEffect(() => {
    let isMounted = true;

    async function initAuth() {
      try {
        // If user explicitly logged out, respect it and do not auto-mint guest session
        if (typeof window !== 'undefined' && sessionStorage.getItem('explicit_logout') === '1') {
          clearSession();
          if (isMounted) {
            setIsLoading(false);
          }
          return;
        }

        // 1. Check local storage first for quick hydration & sanitize poisoned tokens
        const storedToken =
          localStorage.getItem('agentic_auth_token') ||
          localStorage.getItem('sb-access-token') ||
          localStorage.getItem('supabase_access_token') ||
          localStorage.getItem('access_token');
        const storedProfileStr = localStorage.getItem('agentic_user_profile');

        const isValidJwt = Boolean(storedToken && storedToken.trim().split('.').length === 3);

        if (storedToken && !isValidJwt) {
          // Eradicate poisoned or dummy non-JWT sessions immediately
          clearSession();
        } else if (isValidJwt && storedToken && storedProfileStr) {
          try {
            const parsed = JSON.parse(storedProfileStr) as UserProfile;
            if (isMounted) {
              setToken(storedToken);
              setUser(parsed);
            }
          } catch {
            // Ignore parse errors
          }
        }

        // 2. If Supabase client is active, check active Supabase session
        if (supabase) {
          const { data: { session } } = await supabase.auth.getSession();
          if (session && isMounted) {
            const rawRole = session.user.user_metadata?.role || 'shopper';
            const role: UserRole = rawRole === 'merchant_admin' || rawRole === 'admin' ? 'merchant_admin' : 'shopper';
            const profile: UserProfile = {
              id: session.user.id,
              email: session.user.email || 'shopper@agentic-commerce.internal',
              role,
              tier: session.user.user_metadata?.tier || 'standard',
            };
            saveSession(session.access_token, profile);
            return;
          }
        }

        // 3. Auto-bootstrap guest session if completely unauthenticated via singleton promise
        if (!isValidJwt && isMounted) {
          const guestSession = await bootstrapGuestSession();
          if (guestSession && isMounted) {
            setToken(guestSession.token);
            setUser(guestSession.profile);
          }
        }
      } catch (err) {
        console.warn('[AuthContext] Session restoration warning:', err);
      } finally {
        if (isMounted) {
          setIsLoading(false);
        }
      }
    }

    initAuth();

    // Listen for Supabase auth state changes if configured
    let subscription: { unsubscribe: () => void } | null = null;
    if (supabase) {
      const { data } = supabase.auth.onAuthStateChange((_event, session) => {
        if (!isMounted) return;
        if (session) {
          const rawRole = session.user.user_metadata?.role || 'shopper';
          const role: UserRole = rawRole === 'merchant_admin' || rawRole === 'admin' ? 'merchant_admin' : 'shopper';
          const profile: UserProfile = {
            id: session.user.id,
            email: session.user.email || 'shopper@agentic-commerce.internal',
            role,
            tier: session.user.user_metadata?.tier || 'standard',
          };
          saveSession(session.access_token, profile);
        } else if (!localStorage.getItem('agentic_auth_token')) {
          clearSession();
        }
      });
      subscription = data.subscription;
    }

    return () => {
      isMounted = false;
      if (subscription) subscription.unsubscribe();
    };
  }, [saveSession, clearSession]);

  const loginAsGuest = useCallback(async (): Promise<boolean> => {
    if (typeof window !== 'undefined') {
      sessionStorage.removeItem('explicit_logout');
    }
    setIsLoading(true);
    try {
      const res = await bootstrapGuestSession(true);
      if (res) {
        saveSession(res.token, res.profile);
        toast.success('Signed in as Guest Shopper');
        return true;
      }
      throw new Error('Failed to bootstrap guest session');
    } catch (err: any) {
      toast.error(err.message || 'Unable to sign in as guest');
      return false;
    } finally {
      setIsLoading(false);
    }
  }, [saveSession]);

  const loginAsDemo = useCallback(async (_role?: UserRole): Promise<boolean> => {
    return loginAsGuest();
  }, [loginAsGuest]);

  const switchRole = useCallback(async (newRole: UserRole) => {
    await loginAsDemo(newRole);
  }, [loginAsDemo]);

  const loginWithPassword = useCallback(async (email: string, pass: string) => {
    if (typeof window !== 'undefined') {
      sessionStorage.removeItem('explicit_logout');
    }
    setIsLoading(true);
    try {
      if (!supabase) {
        toast.error('Authentication backend unavailable. Please configure NEXT_PUBLIC_SUPABASE_URL.');
        return { success: false, error: 'Authentication service unavailable.' };
      }

      const { data, error } = await supabase.auth.signInWithPassword({
        email,
        password: pass,
      });
      if (error) {
        toast.error(error.message);
        return { success: false, error: error.message };
      }
      if (data.session) {
        const rawRole = data.user.user_metadata?.role || 'shopper';
        const role: UserRole = rawRole === 'merchant_admin' ? 'merchant_admin' : 'shopper';
        const profile: UserProfile = {
          id: data.user.id,
          email: data.user.email || email,
          role,
          tier: data.user.user_metadata?.tier || 'standard',
        };
        saveSession(data.session.access_token, profile);
        toast.success(`Welcome back, ${profile.email}`);
        return { success: true };
      }
      return { success: false, error: 'No active session returned.' };
    } catch (err: any) {
      toast.error(err.message || 'Login failed');
      return { success: false, error: err.message || 'Login failed' };
    } finally {
      setIsLoading(false);
    }
  }, [saveSession]);

  const signUpWithPassword = useCallback(async (email: string, pass: string, role: UserRole = 'shopper') => {
    if (typeof window !== 'undefined') {
      sessionStorage.removeItem('explicit_logout');
    }
    setIsLoading(true);
    try {
      if (!supabase) {
        toast.error('Registration backend unavailable. Please configure NEXT_PUBLIC_SUPABASE_URL.');
        return { success: false, error: 'Registration service unavailable.' };
      }

      const { data, error } = await supabase.auth.signUp({
        email,
        password: pass,
        options: {
          data: {
            role,
            tier: role === 'merchant_admin' ? 'enterprise' : 'standard',
          },
        },
      });
      if (error) {
        toast.error(error.message);
        return { success: false, error: error.message };
      }
      if (data.session) {
        const profile: UserProfile = {
          id: data.user?.id || 'new_user',
          email: data.user?.email || email,
          role,
          tier: role === 'merchant_admin' ? 'enterprise' : 'standard',
        };
        saveSession(data.session.access_token, profile);
        toast.success('Account created successfully');
        return { success: true };
      }
      toast.info('Registration confirmation email sent. Please check your inbox.');
      return { success: true };
    } catch (err: any) {
      toast.error(err.message || 'Sign up failed');
      return { success: false, error: err.message || 'Sign up failed' };
    } finally {
      setIsLoading(false);
    }
  }, [saveSession]);

  const logout = useCallback(async () => {
    setIsLoading(true);
    try {
      if (typeof window !== 'undefined') {
        sessionStorage.setItem('explicit_logout', '1');
      }
      if (supabase) {
        await supabase.auth.signOut();
      }
    } catch (err) {
      console.warn('[AuthContext] Sign out error:', err);
    } finally {
      clearSession();
      if (typeof window !== 'undefined') {
        localStorage.removeItem('agentic_guest_id');
        localStorage.removeItem('agentic_guest_key');
        // Per-user browser state must not carry over to whoever uses this browser next.
        localStorage.removeItem('agentic_commerce_cart');
        sessionStorage.removeItem('agentic_resolution_state');
        sessionStorage.removeItem('agentic_workbench_inflight_query');
      }
      toast.info('Logged out');
      setIsLoading(false);
      if (typeof window !== 'undefined') {
        window.location.href = '/login';
      }
    }
  }, [clearSession]);

  const isMerchant = user?.role === 'merchant_admin';

  return (
    <AuthContext.Provider
      value={{
        user,
        token,
        isLoading,
        isMerchant,
        loginAsGuest,
        loginAsDemo,
        loginWithPassword,
        signUpWithPassword,
        switchRole,
        logout,
      }}
    >
      {children}
    </AuthContext.Provider>
  );
}

export function useAuth() {
  const context = useContext(AuthContext);
  if (!context) {
    throw new Error('useAuth must be used within an AuthProvider');
  }
  return context;
}
