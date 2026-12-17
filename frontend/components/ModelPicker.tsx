'use client';

import React from 'react';
import { Cpu } from 'lucide-react';
import { useFreeModels } from '@/hooks/useFreeModels';

interface ModelPickerProps {
  compact?: boolean;
}

function cleanName(name: string): string {
  return name.replace(/\s*\(free\)\s*$/i, '');
}

/** Lets a visitor choose which free AI model answers their requests. Free models share a small quota. */
export const ModelPicker: React.FC<ModelPickerProps> = ({ compact = false }) => {
  const { models, activeId, select, reload, loading, failed } = useFreeModels();
  const active = models.find((m) => m.id === activeId);
  const busy = (active?.busy_for_s ?? 0) > 0;

  if (failed && models.length === 0) {
    return (
      <p className="text-[11px] text-blade-muted">
        AI model list unavailable.{' '}
        <button type="button" onClick={() => void reload()} className="underline hover:text-blade-high-contrast min-h-[44px] sm:min-h-0">
          Retry
        </button>
      </p>
    );
  }

  return (
    <div className={`flex flex-col gap-1 ${compact ? '' : 'sm:flex-row sm:items-center sm:gap-3'}`}>
      <label htmlFor={compact ? 'model-picker-compact' : 'model-picker'} className="flex items-center gap-1.5 text-xs font-semibold text-blade-high-contrast shrink-0">
        <Cpu className="w-3.5 h-3.5 text-blade-primary-accent" aria-hidden="true" />
        AI model
      </label>
      <select
        id={compact ? 'model-picker-compact' : 'model-picker'}
        value={models.some((m) => m.id === activeId) ? activeId : ''}
        disabled={loading || models.length === 0}
        onChange={(e) => select(e.target.value)}
        className="min-w-0 w-full sm:w-auto sm:max-w-[320px] h-11 sm:h-9 px-2.5 rounded-blade bg-blade-base border border-blade-border text-xs text-blade-high-contrast focus:outline-none focus:border-blade-primary-accent"
      >
        {loading && <option value="">Loading models...</option>}
        {models.map((m) => (
          <option key={m.id} value={m.id}>
            {cleanName(m.name)}
            {m.busy_for_s > 0 ? ' (busy)' : ''}
          </option>
        ))}
      </select>
      {!compact && (
        <p className="text-[11px] text-blade-muted" role={busy ? 'status' : undefined}>
          {busy
            ? 'This model is at its free limit for a moment. Pick another or retry shortly.'
            : 'Free models only. They share a small request limit, so a busy one may need a short wait.'}
        </p>
      )}
    </div>
  );
};
