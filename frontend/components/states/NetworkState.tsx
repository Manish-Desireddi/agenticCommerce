'use client';

import React, { useState, useEffect, useCallback } from 'react';
import { WifiOff, AlertTriangle, RefreshCw, ServerCrash, ShieldAlert, X } from 'lucide-react';
import { useConfig } from '@/context/ConfigContext';

interface ServerOutagePayload {
  status: number;
  detail?: string;
  url?: string;
}

export const NetworkStateBanner: React.FC = () => {
  const { networkCondition, latencyMs, checkBackendHealth } = useConfig();
  const [isChecking, setIsChecking] = useState(false);
  const [retryFailed, setRetryFailed] = useState(false);
  const [serverOutage, setServerOutage] = useState<ServerOutagePayload | null>(null);
  const [isDismissed, setIsDismissed] = useState(false);

  // Global event listener for HTTP 502, 503, 504 server outages
  useEffect(() => {
    const handleOutage = (event: CustomEvent<ServerOutagePayload>) => {
      const code = event.detail?.status;
      if (code && [502, 503, 504].includes(code)) {
        setServerOutage(event.detail);
        setIsDismissed(false);

        // 1. Immediately abort active AbortController fetch/SSE streams
        window.dispatchEvent(new CustomEvent('agentic:abort_streams', { detail: { code } }));

        // 2. Reset stuck chat skeleton states ("Synthesizing Strategy")
        window.dispatchEvent(new CustomEvent('agentic:reset_chat_skeleton', { detail: { reason: `Server returned HTTP ${code}` } }));
      }
    };

    window.addEventListener('agentic:server_outage' as any, handleOutage);
    return () => {
      window.removeEventListener('agentic:server_outage' as any, handleOutage);
    };
  }, []);

  const handleManualCheck = useCallback(async () => {
    setIsChecking(true);
    setRetryFailed(false);
    try {
      const healthy = await checkBackendHealth();
      if (!healthy) {
        setRetryFailed(true);
      } else {
        setServerOutage(null);
        setIsDismissed(false);
        window.dispatchEvent(new CustomEvent('agentic:stream_recovered'));
      }
    } catch {
      setRetryFailed(true);
    } finally {
      setIsChecking(false);
    }
  }, [checkBackendHealth]);

  // Non-blocking dismissible top banner for 502/503/504 Service Outages or Offline Network
  if ((serverOutage || networkCondition === 'offline') && !isDismissed) {
    const isHttpOutage = Boolean(serverOutage);
    const statusCode = serverOutage?.status || 503;
    const title = isHttpOutage
      ? `Server Circuit Breaker (HTTP ${statusCode})`
      : 'System Offline';
    const detailText = isHttpOutage
      ? (serverOutage?.detail || `Temporary upstream degradation (HTTP ${statusCode}). Active browsing remains functional.`)
      : 'Interrupted connection to services. Read-only navigation remains active.';

    return (
      <aside
        className="sticky top-0 z-50 w-full bg-[#141414] border-b border-[#27272A] text-[#FAFAFA] px-4 py-2 text-xs transition-colors"
        role="status"
        aria-live="polite"
      >
        <div className="max-w-[94vw] 2xl:max-w-[1680px] mx-auto flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-2.5 min-w-0">
            <div className="w-6 h-6 rounded bg-[#1E1E1E] border border-[#27272A] flex items-center justify-center shrink-0 text-amber-400">
              {isHttpOutage ? (
                <ServerCrash className="w-3.5 h-3.5" />
              ) : (
                <WifiOff className="w-3.5 h-3.5" />
              )}
            </div>
            <div className="truncate">
              <span className="font-bold text-[#FAFAFA] mr-2">{title}:</span>
              <span className="text-[#A1A1AA]">{detailText}</span>
              {retryFailed && (
                <span className="text-rose-400 font-medium ml-2">Retry failed; verifying again shortly.</span>
              )}
            </div>
          </div>

          <div className="flex items-center gap-2 shrink-0">
            <button
              onClick={handleManualCheck}
              disabled={isChecking}
              className="px-2.5 py-1 bg-[#1E1E1E] hover:bg-[#262626] border border-[#27272A] text-[#FAFAFA] rounded text-xs font-medium flex items-center gap-1.5 transition-colors disabled:opacity-50 cursor-pointer"
            >
              <RefreshCw className={`w-3 h-3 ${isChecking ? 'animate-spin' : ''}`} />
              <span>{isChecking ? 'Checking...' : 'Retry'}</span>
            </button>
            <button
              onClick={() => setIsDismissed(true)}
              className="p-1 text-[#71717A] hover:text-[#FAFAFA] rounded hover:bg-[#1E1E1E] transition-colors cursor-pointer"
              aria-label="Dismiss network warning banner"
            >
              <X className="w-4 h-4" />
            </button>
          </div>
        </div>
      </aside>
    );
  }

  return null;
};
