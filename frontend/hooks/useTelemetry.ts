'use client';

import { useEffect, useState } from 'react';
import type { TelemetrySnapshot } from '@/types/workbench.types';
import { sharedA2AStream, type SharedStreamState, type SpanTelemetry } from '@/utils/sharedA2AStream';

export function useTelemetry(enabled: boolean = true): {
  snapshot: TelemetrySnapshot;
  isOnline: boolean;
  lastUpdated: number | null;
  events: any[];
  subagents?: any[];
  spans: SpanTelemetry[];
  traceSpans: SpanTelemetry[];
} {
  const [streamState, setStreamState] = useState<SharedStreamState>(sharedA2AStream.getState());

  useEffect(() => {
    if (!enabled) return;

    const unsubscribe = sharedA2AStream.subscribe((next) => {
      setStreamState(next);
    });

    return unsubscribe;
  }, [enabled]);

  return {
    snapshot: streamState.snapshot,
    isOnline: streamState.isOnline,
    lastUpdated: streamState.lastUpdated,
    events: streamState.events,
    subagents: streamState.subagents,
    spans: streamState.spans,
    traceSpans: streamState.spans,
  };
}
