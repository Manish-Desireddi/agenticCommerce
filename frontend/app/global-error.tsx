'use client';

import React, { useEffect } from 'react';
import { ErrorFallbackCard } from '@/components/states/ErrorFallbackCard';
import { captureException } from '@/utils/analytics';

export default function GlobalError({
  error,
  reset,
}: {
  error: Error & { digest?: string };
  reset: () => void;
}) {
  useEffect(() => {
    console.error('Global application error caught:', error);
    captureException(error, { digest: error.digest, context: 'global_error_boundary' });
  }, [error]);

  return (
    <html lang="en">
      <body>
        <div className="min-h-dvh flex items-center justify-center bg-blade-base p-4 font-sans">
          <ErrorFallbackCard
            title="Critical Application Error"
            description="The application encountered a fatal structural or hydration error."
            errorMessage={error.message}
            buttonText="Restart Application"
            onReset={reset}
            cardClassName="bg-blade-surface border border-blade-border  rounded-xl p-8 max-w-lg w-full text-center space-y-6 text-blade-high-contrast"
            buttonClassName="w-full py-2.5 px-4 bg-blade-primary-accent hover:bg-blade-primary-accent-hover text-white font-semibold rounded-[6px] transition-colors flex items-center justify-center gap-2 cursor-pointer"
          />
        </div>
      </body>
    </html>
  );
}
