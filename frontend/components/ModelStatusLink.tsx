'use client';

import React from 'react';
import Link from 'next/link';
import { Cpu } from 'lucide-react';
import { useFreeModels } from '@/hooks/useFreeModels';

interface ModelStatusLinkProps {
  /** Open Settings in a new tab so an unfinished form (e.g. an offer) is not lost; the pick syncs back via storage events. */
  newTab?: boolean;
}

/** Shows which free model answers this visitor's requests; the choice itself lives on the Settings page. */
export const ModelStatusLink: React.FC<ModelStatusLinkProps> = ({ newTab = false }) => {
  const { models, activeId, activeName, loading } = useFreeModels();
  const busySeconds = models.find((m) => m.id === activeId)?.busy_for_s ?? 0;
  const name = (activeName ?? 'Free Models Router').replace(/\s*\(free\)\s*$/i, '');

  return (
    <p className="flex flex-wrap items-center gap-x-2 gap-y-1 text-xs text-blade-muted" role={busySeconds > 0 ? 'status' : undefined}>
      <Cpu className="w-3.5 h-3.5 text-blade-primary-accent shrink-0" aria-hidden="true" />
      <span>
        AI model: <strong className="text-blade-high-contrast font-semibold">{loading ? '…' : name}</strong>
        {busySeconds > 0 && <span className="text-amber-400"> (busy for about {Math.ceil(busySeconds)}s)</span>}
      </span>
      <Link
        href="/settings#ai-model"
        {...(newTab ? { target: '_blank', rel: 'noopener', 'aria-label': 'Change AI model (opens in a new tab)' } : {})}
        className="inline-flex items-center min-h-[44px] sm:min-h-0 text-blade-primary-accent hover:underline font-semibold"
      >
        Change
      </Link>
    </p>
  );
};
