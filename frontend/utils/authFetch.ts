/**
 * frontend/utils/authFetch.ts
 *
 * Production authenticated fetch client with:
 * - Automatic X-Idempotency-Key header attachment on mutations (POST, PUT, PATCH, DELETE)
 * - Anti-race in-flight mutation deduplication (prevents double-charge and duplicate submissions)
 * - Bearer JWT injection with strict structural validation
 * - Silent guest token refresh / downgrade on 401/403
 */

import { getApiEndpoint } from './apiConfig';
import { bootstrapGuestSession } from '@/context/AuthContext';

const inFlightMutations = new Map<string, Promise<Response>>();
// Identical reads issued while one is already in flight (e.g. several components asking for the profile on load) share it.
const inFlightReads = new Map<string, Promise<Response>>();

/**
 * Computes a SHA-256 hash string for an idempotency seed.
 */
async function computeHash(message: string): Promise<string> {
  if (typeof window !== 'undefined' && window.crypto && window.crypto.subtle) {
    try {
      const msgUint8 = new TextEncoder().encode(message);
      const hashBuffer = await window.crypto.subtle.digest('SHA-256', msgUint8);
      const hashArray = Array.from(new Uint8Array(hashBuffer));
      return hashArray.map((b) => b.toString(16).padStart(2, '0')).join('');
    } catch {
      // Fallback below
    }
  }

  // Fast deterministic fallback hash
  let hash = 0;
  for (let i = 0; i < message.length; i++) {
    const char = message.charCodeAt(i);
    hash = (hash << 5) - hash + char;
    hash |= 0;
  }
  return `fallback-${Math.abs(hash).toString(16)}-${Date.now()}`;
}

export interface AuthFetchOptions extends RequestInit {
  /** Abort after this many ms (default 30s). 0 disables the timer; the caller's own signal still applies. */
  timeoutMs?: number;
}

const DEFAULT_TIMEOUT_MS = 30_000;
const MAX_RATE_LIMIT_WAIT_MS = 3_000;

/** Combines the caller's signal with a timeout so no request can hang a screen forever. */
function withTimeout(signal: AbortSignal | null | undefined, timeoutMs: number): { signal: AbortSignal; done: () => void } {
  const controller = new AbortController();
  const onCallerAbort = () => controller.abort(signal?.reason ?? new DOMException('Request cancelled', 'AbortError'));
  if (signal) {
    if (signal.aborted) onCallerAbort();
    else signal.addEventListener('abort', onCallerAbort, { once: true });
  }
  const timer = timeoutMs > 0
    ? setTimeout(() => controller.abort(new DOMException(`Request timed out after ${timeoutMs}ms`, 'TimeoutError')), timeoutMs)
    : null;
  return {
    signal: controller.signal,
    done: () => {
      if (timer) clearTimeout(timer);
      signal?.removeEventListener('abort', onCallerAbort);
    },
  };
}

export const MODEL_STORAGE_KEY = 'agentic_model_id';

async function timedFetch(url: string, init: RequestInit, timeoutMs: number): Promise<Response> {
  const { signal, done } = withTimeout(init.signal, timeoutMs);
  try {
    return await fetch(url, { ...init, signal });
  } finally {
    done();
  }
}

/** One polite retry for a rate-limited read; mutations are never replayed automatically. */
async function fetchWithRateLimitRetry(url: string, init: RequestInit, timeoutMs: number, canRetry: boolean): Promise<Response> {
  const res = await timedFetch(url, init, timeoutMs);
  if (res.status !== 429 || !canRetry) return res;
  const retryAfter = Number(res.headers.get('Retry-After'));
  const waitMs = Math.min(Number.isFinite(retryAfter) && retryAfter > 0 ? retryAfter * 1000 : 1000, MAX_RATE_LIMIT_WAIT_MS);
  await new Promise((resolve) => setTimeout(resolve, waitMs));
  return timedFetch(url, init, timeoutMs);
}

/** True when the stored session belongs to a guest (never silently replaces a real signed-in account). */
function isGuestSession(): boolean {
  try {
    const raw = localStorage.getItem('agentic_user_profile');
    if (!raw) return true;
    const profile = JSON.parse(raw);
    return typeof profile?.id === 'string' && profile.id.startsWith('usr_guest_');
  } catch {
    return false;
  }
}

/** Guest tokens expire; mint a fresh one and report whether the caller can retry the request once. */
async function refreshExpiredGuestToken(headers: Headers): Promise<boolean> {
  if (typeof window === 'undefined' || sessionStorage.getItem('explicit_logout') === '1' || !isGuestSession()) return false;
  ['agentic_auth_token', 'sb-access-token', 'supabase_access_token', 'access_token'].forEach((k) => localStorage.removeItem(k));
  const session = await bootstrapGuestSession(true);
  if (!session?.token) return false;
  headers.set('Authorization', `Bearer ${session.token}`);
  return true;
}

export async function authFetch(
  endpoint: string,
  rawOptions: AuthFetchOptions = {}
): Promise<Response> {
  const res = await authFetchOnce(endpoint, rawOptions);
  if (res.status !== 401 || endpoint.includes('/auth/')) return res;
  const retryHeaders = new Headers(rawOptions.headers || {});
  // A 401 means the request was rejected before it was processed, so one retry is safe for mutations too.
  if (retryHeaders.has('Authorization') || !(await refreshExpiredGuestToken(retryHeaders))) return res;
  return authFetchOnce(endpoint, { ...rawOptions, headers: retryHeaders });
}

async function authFetchOnce(
  endpoint: string,
  rawOptions: AuthFetchOptions = {}
): Promise<Response> {
  const { timeoutMs = DEFAULT_TIMEOUT_MS, ...options } = rawOptions;
  const url = getApiEndpoint(endpoint);
  const method = (options.method || 'GET').toUpperCase();
  const headers = new Headers(options.headers || {});

  // Retrieve tokens from browser storage
  let attachedBearer = false;
  if (typeof window !== 'undefined') {
    const rawToken =
      localStorage.getItem('agentic_auth_token') ||
      localStorage.getItem('sb-access-token') ||
      localStorage.getItem('supabase_access_token') ||
      localStorage.getItem('access_token');

    if (rawToken && !headers.has('Authorization')) {
      const clean = rawToken.trim();
      // Strict JWT format validation: must have exactly 3 dot-separated Base64 segments
      if (clean.split('.').length === 3) {
        headers.set('Authorization', `Bearer ${clean}`);
        attachedBearer = true;
      } else {
        localStorage.removeItem('agentic_auth_token');
        localStorage.removeItem('sb-access-token');
        localStorage.removeItem('supabase_access_token');
        localStorage.removeItem('access_token');
        localStorage.removeItem('agentic_user_profile');
        localStorage.removeItem('agentic_user_role');
      }
    }

    // Auto-bootstrap guest session singleton if request has no bearer, is not an auth/health route, and user didn't explicitly log out
    const isExplicitLogout = sessionStorage.getItem('explicit_logout') === '1';
    if (!headers.has('Authorization') && !endpoint.includes('/auth/') && !endpoint.includes('/health') && !isExplicitLogout) {
      const guestSession = await bootstrapGuestSession();
      if (guestSession?.token) {
        headers.set('Authorization', `Bearer ${guestSession.token}`);
        attachedBearer = true;
      }
    }

    // The shopper's own free-model pick is per request, so one visitor's choice never changes anyone else's.
    const pickedModel = localStorage.getItem(MODEL_STORAGE_KEY);
    if (pickedModel && !headers.has('X-Model-Id') && !endpoint.includes('/auth/')) {
      headers.set('X-Model-Id', pickedModel);
    }

    // A user's OpenRouter key is stored server-side (encrypted); it is never kept in the browser or sent per request.
    localStorage.removeItem('agentic_openrouter_key');
  }

  if (
    options.body &&
    !(options.body instanceof FormData) &&
    !headers.has('Content-Type')
  ) {
    headers.set('Content-Type', 'application/json');
  }

  // Idempotency Key Generation & Deduplication for mutating requests
  const isMutation = ['POST', 'PUT', 'PATCH', 'DELETE'].includes(method);
  let idempotencyKey = headers.get('X-Idempotency-Key');

  if (isMutation) {
    if (!idempotencyKey) {
      // 5-minute sliding window time-bucket to allow deliberate retry post-window
      const timeBucket = Math.floor(Date.now() / 300_000);
      const bodyStr = typeof options.body === 'string' ? options.body : '';
      // The model is part of the key: the same offer sent to a different model is a new request, not a replay.
      const seed = `${method}:${url}:${bodyStr}:${headers.get('X-Model-Id') || ''}:${timeBucket}`;
      idempotencyKey = await computeHash(seed);
      headers.set('X-Idempotency-Key', idempotencyKey);
    }

    // Anti-race in-flight deduplication
    const flightKey = `${method}:${url}:${idempotencyKey}`;
    if (inFlightMutations.has(flightKey)) {
      const existingPromise = inFlightMutations.get(flightKey)!;
      const res = await existingPromise;
      return res.clone();
    }

    const fetchPromise = (async () => {
      try {
        return await fetchWithRateLimitRetry(url, { ...options, headers }, timeoutMs, false);
      } finally {
        inFlightMutations.delete(flightKey);
      }
    })();

    inFlightMutations.set(flightKey, fetchPromise);
    return fetchPromise;
  }

  // Standard non-mutating request
  if (method !== 'GET' || options.signal) {
    return fetchWithRateLimitRetry(url, { ...options, headers }, timeoutMs, method === 'GET');
  }

  const readKey = `${url}|${headers.get('Authorization') || ''}`;
  const pending = inFlightReads.get(readKey);
  if (pending) return (await pending).clone();

  const request = fetchWithRateLimitRetry(url, { ...options, headers }, timeoutMs, true).finally(() => {
    inFlightReads.delete(readKey);
  });
  inFlightReads.set(readKey, request);
  return (await request).clone();
}
