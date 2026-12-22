'use client';

/**
 * frontend/utils/sharedA2AStream.ts
 *
 * Singleton SSE stream multiplexer.
 * Consolidates all SSE connections to /api/v1/stream/a2a into a single shared,
 * ticket-authenticated stream, preventing duplicate network connections,
 * eliminating raw JWTs from URL query strings, and reconnecting automatically on auth changes.
 */

import { getApiEndpoint } from './apiConfig';
import {
  DEFAULT_SNAPSHOT,
  parseTelemetryPayload,
  mergeTelemetrySnapshot,
  mapEventsToSubagents,
} from '@/hooks/telemetryHelpers';
import type { TelemetrySnapshot, SubAgentRecord } from '@/types/workbench.types';

export interface SpanTelemetry {
  id: string;
  name: string;
  parentId: string | null;
  latencyMs: number;
  status: 'OK' | 'ERROR';
  details: string;
  metadata?: Record<string, string | number>;
}

export interface SharedStreamState {
  snapshot: TelemetrySnapshot;
  isOnline: boolean;
  lastUpdated: number | null;
  events: any[];
  subagents: SubAgentRecord[];
  spans: SpanTelemetry[];
}

type Listener = (state: SharedStreamState) => void;

class SharedA2AStreamManager {
  private eventSource: EventSource | null = null;
  private listeners = new Set<Listener>();
  private reconnectTimeout: ReturnType<typeof setTimeout> | null = null;
  private activeToken: string | null = null;
  private connecting = false;

  private state: SharedStreamState = {
    snapshot: DEFAULT_SNAPSHOT,
    isOnline: false,
    lastUpdated: null,
    events: [],
    subagents: [],
    spans: [],
  };

  constructor() {
    if (typeof window !== 'undefined') {
      window.addEventListener('storage', (e) => {
        if (e.key === 'agentic_auth_token' || e.key === 'sb-access-token') {
          this.handleAuthChange();
        }
      });
      window.addEventListener('agentic:auth_changed', () => {
        this.handleAuthChange();
      });
    }
  }

  public getState(): SharedStreamState {
    return this.state;
  }

  public subscribe(listener: Listener): () => void {
    this.listeners.add(listener);
    // Send immediate current state
    listener(this.state);

    if (this.listeners.size === 1) {
      this.connect();
    }

    return () => {
      this.listeners.delete(listener);
      if (this.listeners.size === 0) {
        this.disconnect();
      }
    };
  }

  private notify() {
    this.listeners.forEach((listener) => {
      listener(this.state);
    });
  }

  private handleAuthChange() {
    if (typeof window === 'undefined') return;
    const currentToken =
      localStorage.getItem('agentic_auth_token') ||
      localStorage.getItem('sb-access-token');
    const trimmed = currentToken?.trim() || null;

    if (trimmed !== this.activeToken) {
      this.disconnect();
      if (this.listeners.size > 0) {
        this.connect();
      }
    }
  }

  private scheduleReconnect(delayMs: number = 5000) {
    if (this.listeners.size > 0 && !this.reconnectTimeout) {
      this.reconnectTimeout = setTimeout(() => {
        this.reconnectTimeout = null;
        if (this.listeners.size > 0) {
          this.connect();
        }
      }, delayMs);
    }
  }

  private async connect() {
    if (typeof window === 'undefined') return;
    if (this.eventSource || this.connecting) return;

    this.connecting = true;
    const rawToken =
      localStorage.getItem('agentic_auth_token') ||
      localStorage.getItem('sb-access-token');

    const token = rawToken?.trim() || null;
    this.activeToken = token;

    if (!token) {
      // Stream requires an authenticated identity; await login or auth event
      this.connecting = false;
      return;
    }

    const baseStreamUrl = getApiEndpoint('/stream/a2a');
    let sseUrl = baseStreamUrl;

    try {
      const ticketUrl = getApiEndpoint('/stream/ticket');
      const res = await fetch(ticketUrl, {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          Authorization: `Bearer ${token}`,
        },
      });
      if (res.ok) {
        const data = await res.json();
        if (data?.ticket) {
          sseUrl = `${baseStreamUrl}?ticket=${encodeURIComponent(data.ticket)}`;
        } else {
          this.connecting = false;
          this.scheduleReconnect();
          return;
        }
      } else {
        this.connecting = false;
        if (res.status === 401 || res.status === 403) {
          return;
        }
        this.scheduleReconnect();
        return;
      }
    } catch {
      this.connecting = false;
      this.scheduleReconnect();
      return;
    }

    try {
      const es = new EventSource(sseUrl);
      this.eventSource = es;
      this.connecting = false;

      es.onopen = () => {
        this.state = {
          ...this.state,
          isOnline: true,
          lastUpdated: Date.now(),
        };
        this.notify();
      };

      es.onmessage = (event) => {
        const payload = parseTelemetryPayload(event.data);
        if (!payload) return;

        // Process subagents
        let nextSubagents = this.state.subagents;
        if (payload.type === 'stream_start' || payload.event === 'stream_start') {
          nextSubagents = [];
        } else if (payload.type === 'swarm_update' && Array.isArray(payload.subagents)) {
          nextSubagents = payload.subagents;
        } else {
          const mapped = mapEventsToSubagents([payload]);
          if (mapped && mapped.length > 0) {
            const formatted: SubAgentRecord[] = mapped.map((m: any) => ({
              agent_id: m.name || 'agent_worker',
              role: 'Subagent Worker',
              tool_invoked: m.name || 'tool_exec',
              action_taken: m.status || 'Active',
              status: ((m.status || 'SUCCESS').toUpperCase()) as any,
              output_summary: `Subagent ${m.name || 'worker'} active`,
              latency_ms: m.latency_ms || 0,
              confidence_score: m.confidence_score,
            }));
            nextSubagents = [...nextSubagents, ...formatted].slice(-30);
          }
        }

        const nextEvents = [payload, ...this.state.events].slice(0, 50);
        const nextSnapshot = mergeTelemetrySnapshot(this.state.snapshot, payload);

        // Process live hierarchical OpenTelemetry trace spans
        let nextSpans = this.state.spans;
        if (Array.isArray(payload.spans) && payload.spans.length > 0) {
          nextSpans = payload.spans;
        } else if (Array.isArray(payload.trace_spans) && payload.trace_spans.length > 0) {
          nextSpans = payload.trace_spans;
        } else if (payload.type === 'hierarchical_otel_span' && payload.name) {
          const existingIdx = nextSpans.findIndex((s) => s.name === payload.name);
          const formattedSpan: SpanTelemetry = {
            id: payload.span_id || `sp_${Date.now()}`,
            name: payload.name,
            parentId: payload.parent_span_id || null,
            latencyMs: Number(payload.duration_ms || payload.latency_ms || 0),
            status: payload.status === 'ERROR' ? 'ERROR' : 'OK',
            details: payload.attributes?.details || payload.attributes?.critique || 'Live Distributed Trace',
            metadata: payload.attributes
          };
          if (existingIdx >= 0) {
            nextSpans = [...nextSpans];
            nextSpans[existingIdx] = formattedSpan;
          } else {
            nextSpans = [...nextSpans, formattedSpan].slice(-12);
          }
        }

        this.state = {
          snapshot: nextSnapshot,
          isOnline: true,
          lastUpdated: Date.now(),
          events: nextEvents,
          subagents: nextSubagents,
          spans: nextSpans,
        };
        this.notify();
      };

      es.onerror = () => {
        this.state = {
          ...this.state,
          isOnline: false,
        };
        this.notify();
        this.disconnect();
        this.scheduleReconnect(5000);
      };
    } catch (err) {
      this.connecting = false;
      console.error('[SharedA2AStream] Failed to initialize EventSource:', err);
      this.state = { ...this.state, isOnline: false };
      this.notify();
    }
  }

  private disconnect() {
    this.connecting = false;
    if (this.reconnectTimeout) {
      clearTimeout(this.reconnectTimeout);
      this.reconnectTimeout = null;
    }
    if (this.eventSource) {
      this.eventSource.close();
      this.eventSource = null;
    }
  }
}

export const sharedA2AStream = new SharedA2AStreamManager();
