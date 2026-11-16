/**
 * GDPR-Compliant Client Analytics & Observability Engine
 * Integrates PostHog product telemetry and Sentry exception capture with privacy-by-design standards.
 */

import posthog from 'posthog-js';
import * as Sentry from '@sentry/browser';
import { authFetch } from './apiConfig';

export type ConsentStatus = 'granted' | 'denied' | 'pending';

export interface ConsentPreferences {
  status: ConsentStatus;
  essential: boolean;
  analytics: boolean;
  personalization: boolean;
  functional: boolean;
  timestamp: string;
}

export const CONSENT_STORAGE_KEY = 'agentic_commerce_cookie_consent_v1';
export const CONSENT_COOKIE_KEY = 'agentic_consent_v1';
export const VISITOR_COOKIE_KEY = 'agentic_visitor_id';

let isTelemetryInitialized = false;

/**
 * Validates telemetry provider keys and DSNs.
 * Returns false whenever the key is empty, undefined, whitespace,
 * or contains "placeholder" / "example" (case-insensitive).
 */
export function isValidTelemetryKey(val?: string): boolean {
  if (!val || typeof val !== 'string') return false;
  const trimmed = val.trim();
  if (trimmed === '') return false;
  const lower = trimmed.toLowerCase();
  if (lower.includes('placeholder') || lower.includes('example')) return false;
  return true;
}

export function initTelemetry(): void {
  if (typeof window === 'undefined' || isTelemetryInitialized) return;

  const rawKey = process.env.NEXT_PUBLIC_POSTHOG_KEY;
  const isKeyValid =
    typeof rawKey === 'string' &&
    rawKey.startsWith('phc_') &&
    rawKey !== 'phc_placeholder_key' &&
    rawKey !== 'phc_agentic_commerce_telemetry' &&
    isValidTelemetryKey(rawKey) &&
    hasAnalyticsConsent();

  if (isKeyValid) {
    try {
      posthog.init(rawKey!.trim(), {
        api_host: process.env.NEXT_PUBLIC_POSTHOG_HOST || 'https://us.i.posthog.com',
        capture_pageview: false,
        persistence: 'localStorage',
        disable_external_dependency_loading: true,
        advanced_disable_decide: true,
        advanced_disable_feature_flags: true,
        autocapture: false,
        disable_session_recording: true,
        on_xhr_error: (failedRequest: any) => {
          const status = failedRequest?.status;
          if (status === 401 || status === 404) {
            try {
              posthog.opt_out_capturing();
            } catch {
              // Non-fatal opt out
            }
          }
        },
      });
    } catch (err) {
      if (process.env.NODE_ENV !== 'production') {
        console.debug('[PostHog Init] Non-fatal initialization note:', err);
      }
    }
  } else {
    try {
      posthog.opt_out_capturing();
    } catch {
      // Non-fatal opt out
    }
  }

  const rawSentryDsn = process.env.NEXT_PUBLIC_SENTRY_DSN;
  if (isValidTelemetryKey(rawSentryDsn)) {
    try {
      Sentry.init({
        dsn: rawSentryDsn!.trim(),
        tracesSampleRate: 1.0,
      });
    } catch (err) {
      if (process.env.NODE_ENV !== 'production') {
        console.debug('[Sentry Init] Non-fatal initialization note:', err);
      }
    }
  }

  isTelemetryInitialized = true;
}

export function captureException(error: any, context?: Record<string, any>): void {
  if (typeof window === 'undefined') return;
  try {
    Sentry.captureException(error, { extra: context });
  } catch {
    // Non-fatal exception reporting fallback
  }
}

export function getOrSetVisitorId(): string {
  if (typeof document === 'undefined') return '';
  try {
    const match = document.cookie.match(/(?:^|;\s*)agentic_visitor_id=([^;]+)/);
    if (match && match[1]) {
      return decodeURIComponent(match[1]);
    }
    const newVisitorId = `vis_${Math.random().toString(36).substring(2, 11)}_${Date.now()}`;
    document.cookie = `${VISITOR_COOKIE_KEY}=${encodeURIComponent(newVisitorId)}; path=/; max-age=31536000; SameSite=Lax`;
    return newVisitorId;
  } catch {
    return 'vis_anonymous';
  }
}

export function getCookieConsent(): ConsentPreferences | null {
  if (typeof window === 'undefined' || typeof document === 'undefined') return null;

  try {
    const match = document.cookie.match(new RegExp(`(?:^|;\\s*)${CONSENT_COOKIE_KEY}=([^;]+)`));
    if (match && match[1]) {
      return JSON.parse(decodeURIComponent(match[1])) as ConsentPreferences;
    }
  } catch {
    // Cookie parse fallback
  }

  try {
    const raw = localStorage.getItem(CONSENT_STORAGE_KEY) || localStorage.getItem('agentic_cookie_consent');
    if (raw) {
      return JSON.parse(raw) as ConsentPreferences;
    }
  } catch {
    // Storage read fallback
  }

  return null;
}

export function hasAnalyticsConsent(): boolean {
  const consent = getCookieConsent();
  if (!consent) return false;
  return consent.status === 'granted' && consent.analytics === true;
}

export function saveDetailedConsent(prefs: {
  analytics: boolean;
  personalization: boolean;
}): ConsentPreferences {
  const granted = prefs.analytics || prefs.personalization;
  const preferences: ConsentPreferences = {
    status: granted ? 'granted' : 'denied',
    essential: true,
    analytics: prefs.analytics,
    personalization: prefs.personalization,
    functional: true,
    timestamp: new Date().toISOString(),
  };

  if (!prefs.analytics) {
    try {
      posthog.opt_out_capturing();
    } catch {
      // Non-fatal opt out
    }
    if (typeof document !== 'undefined') {
      try {
        document.cookie = `${VISITOR_COOKIE_KEY}=; path=/; expires=Thu, 01 Jan 1970 00:00:00 GMT; SameSite=Lax`;
        const cookies = document.cookie.split(';');
        for (const cookie of cookies) {
          const eqPos = cookie.indexOf('=');
          const name = eqPos > -1 ? cookie.substr(0, eqPos).trim() : cookie.trim();
          if (name.startsWith('ph_') || name.includes('posthog')) {
            document.cookie = `${name}=; path=/; expires=Thu, 01 Jan 1970 00:00:00 GMT; SameSite=Lax`;
          }
        }
      } catch {
        // Non-fatal cookie cleanup
      }
    }
  }

  if (typeof document !== 'undefined') {
    try {
      document.cookie = `${CONSENT_COOKIE_KEY}=${encodeURIComponent(JSON.stringify(preferences))}; path=/; max-age=31536000; SameSite=Lax`;
      if (prefs.analytics) {
        getOrSetVisitorId();
      }
    } catch {
      // Cookie write non-fatal
    }
  }

  if (typeof window !== 'undefined') {
    try {
      localStorage.setItem(CONSENT_STORAGE_KEY, JSON.stringify(preferences));
      window.dispatchEvent(new CustomEvent('cookie_consent_changed', { detail: preferences }));
    } catch {
      // Storage write error non-fatal
    }
  }

  return preferences;
}

export function saveCookieConsent(granted: boolean): ConsentPreferences {
  return saveDetailedConsent({
    analytics: granted,
    personalization: granted,
  });
}

export function trackEvent(eventName: string, properties?: Record<string, any>): void {
  if (typeof window === 'undefined') return;

  if (!hasAnalyticsConsent()) {
    return;
  }

  const visitorId = getOrSetVisitorId();

  const sanitizedProperties: Record<string, any> = {
    ...(properties || {}),
    visitor_id: visitorId,
  };
  delete sanitizedProperties.email;
  delete sanitizedProperties.phone;
  delete sanitizedProperties.name;
  delete sanitizedProperties.password;
  delete sanitizedProperties.card_number;

  // PostHog event ingestion
  try {
    posthog.capture(eventName, sanitizedProperties);
  } catch {
    // Non-fatal
  }

  if (process.env.NODE_ENV !== 'production') {
    console.debug(`[Analytics Track] ${eventName}:`, sanitizedProperties);
  }

  // Fire-and-forget ingestion to backend analytics beacon
  authFetch('/commerce/analytics', {
    method: 'POST',
    body: JSON.stringify({
      event: eventName,
      properties: sanitizedProperties,
    }),
  }).catch((err) => {
    if (process.env.NODE_ENV !== 'production') {
      console.debug('[Analytics Track] Failed to send telemetry event:', err);
    }
  });
}
