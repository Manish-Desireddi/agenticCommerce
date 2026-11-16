'use client';

import { useState, useEffect, useCallback } from 'react';
import type { SubAgentRecord } from '@/types/workbench.types';
import { sharedA2AStream } from '@/utils/sharedA2AStream';

export function useWorkbenchStream() {
  const [subagents, setSubagents] = useState<SubAgentRecord[]>(
    sharedA2AStream.getState().subagents
  );

  useEffect(() => {
    const unsubscribe = sharedA2AStream.subscribe((next) => {
      // Prevent idle SSE heartbeats from wiping out active query traces
      if (!next?.subagents || next.subagents.length === 0) {
        return;
      }

      setSubagents((prev) => {
        const map = new Map<string, SubAgentRecord>();
        for (const s of prev) {
          const key = (s as any).name || s.tool_invoked || s.agent_id;
          if (key) map.set(key, s);
        }

        for (const incoming of next.subagents) {
          const key = (incoming as any).name || incoming.tool_invoked || incoming.agent_id;
          if (!key) continue;

          const existing = map.get(key);
          const incomingStatus = String(incoming.status || '').toLowerCase();
          const existingStatus = String(existing?.status || '').toLowerCase();

          // Preserve 'completed' status over 'active'
          const status =
            existingStatus === 'completed' && incomingStatus === 'active'
              ? existing!.status
              : incoming.status || existing?.status || 'completed';

          // Retain non-zero latency_ms from active query turns
          const latency_ms = Number(incoming.latency_ms || existing?.latency_ms || 0);

          map.set(key, {
            ...existing,
            ...incoming,
            status,
            latency_ms,
          });
        }

        return Array.from(map.values());
      });
    });

    return unsubscribe;
  }, []);

  const handleSetSubagents = useCallback((incoming: SubAgentRecord[] | ((prev: SubAgentRecord[]) => SubAgentRecord[])) => {
    setSubagents(incoming);
  }, []);

  return {
    subagents,
    setSubagents: handleSetSubagents,
  };
}
