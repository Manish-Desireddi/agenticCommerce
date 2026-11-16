'use client';

import React, { useEffect, useCallback } from 'react';
import { ErrorFallbackCard } from '@/components/states/ErrorFallbackCard';
import { captureException } from '@/utils/analytics';

export default function ErrorBoundary({
  error,
  reset,
}: {
  error: Error & { digest?: string };
  reset: () => void;
}) {
  useEffect(() => {
    console.error('App routing error caught by error.tsx:', error);
    captureException(error, { digest: error.digest, context: 'app_error_boundary' });
  }, [error]);

  const handleReset = useCallback(() => {
    try {
      if (typeof window !== 'undefined') {
        window.sessionStorage?.removeItem('wb_sess_id');
        window.sessionStorage?.removeItem('agentic_workbench_turns');
        window.sessionStorage?.removeItem('agentic_workbench_state');
        window.sessionStorage?.removeItem('agentic_workbench_cards');
        window.dispatchEvent(new CustomEvent('agentic:workbench_reset'));
      }
    } catch {
      // Ignore storage errors
    }
    reset();
  }, [reset]);

  return (
    <div className="min-h-dvh flex items-center justify-center bg-blade-base p-4">
      <ErrorFallbackCard
        title="Something went wrong"
        description="We encountered a temporary issue while loading this page. Please try again or return to the catalog."
        errorMessage={error.message}
        buttonText="Try Again"
        onReset={handleReset}
        cardClassName="bg-blade-surface border border-blade-border  rounded-xl p-8 max-w-lg w-full text-center space-y-6 text-blade-high-contrast"
        buttonClassName="w-full py-2.5 px-4 bg-blade-primary-accent hover:bg-blade-primary-accent-hover text-white font-semibold rounded-[6px] transition-colors flex items-center justify-center gap-2 cursor-pointer"
      />
    </div>
  );
}
