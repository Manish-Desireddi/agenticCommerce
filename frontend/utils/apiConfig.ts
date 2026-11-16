/**
 * frontend/utils/apiConfig.ts
 * 
 * Centralized API configuration and URL resolution utility.
 * Enforces strict production validation:
 * - Rejects localhost / 127.0.0.1 endpoints in production builds.
 * - Supports dual-origin relative fallback via window.location in browser production environments.
 * - Throws explicit, actionable errors when NEXT_PUBLIC_API_URL is missing in SSR production.
 */

function isProductionEnvironment(): boolean {
  return (
    process.env.NODE_ENV === 'production' ||
    process.env.NEXT_PUBLIC_ENVIRONMENT === 'production'
  );
}

export function getApiBaseUrl(): string {
  const rawUrl = process.env.NEXT_PUBLIC_API_URL?.trim();
  const isProd = isProductionEnvironment();

  if (rawUrl && rawUrl.length > 0) {
    const normalized = rawUrl.replace(/\/+$/, '');
    if (isProd && (normalized.includes('localhost') || normalized.includes('127.0.0.1'))) {
      throw new Error(
        `[apiConfig] Production configuration violation: NEXT_PUBLIC_API_URL must not point to localhost in production (${normalized}).`
      );
    }
    return normalized;
  }

  // Fallback handling when NEXT_PUBLIC_API_URL is unset
  if (isProd) {
    if (typeof window !== 'undefined' && window.location && window.location.origin) {
      const origin = window.location.origin.replace(/\/+$/, '');
      if (origin.includes('localhost') || origin.includes('127.0.0.1')) {
        throw new Error(
          `[apiConfig] Production configuration violation: Client origin is localhost (${origin}).`
        );
      }
      return `${origin}/api/v1`;
    }
    throw new Error(
      '[apiConfig] Production configuration violation: NEXT_PUBLIC_API_URL is required in production environments.'
    );
  }

  // Development fallback
  return 'http://localhost:8000/api/v1';
}

export function getApiEndpoint(path: string): string {
  const base = getApiBaseUrl();
  const cleanPath = path.startsWith('/') ? path : `/${path}`;

  // If base already contains /api/v1 and path starts with /api/v1, de-duplicate
  if (base.endsWith('/api/v1') && cleanPath.startsWith('/api/v1/')) {
    return `${base}${cleanPath.substring(7)}`;
  }
  
  // If base does not contain /api/v1 and path does not have it, prefix /api/v1
  if (!base.includes('/api/v1') && !cleanPath.startsWith('/api/v1/')) {
    return `${base}/api/v1${cleanPath}`;
  }

  return `${base}${cleanPath}`;
}

export { authFetch } from './authFetch';

