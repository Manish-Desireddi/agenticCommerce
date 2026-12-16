import type { TelemetrySnapshot, SubAgentRecord } from '@/types/workbench.types';

export const DEFAULT_SNAPSHOT: TelemetrySnapshot = {
  activeModel: 'AI shopping assistant',
  vectorIndexCount: 10032,
  vectorQueryLatencyMs: 0,
  gatingDailyUsedInr: 0,
  gatingDailyCapInr: 500000,
  uptime: 0,
  promptTokens: 1420,
  completionTokens: 380,
  totalTokens: 1800,
  costUsd: 0.000441,
  costInr: 0.0373,
  cacheHitRatio: 0.884,
};

function extractTelemetryData(payload: any): any {
  if (payload?.jsonrpc === '2.0' && payload?.params) {
    return payload.params;
  }
  if (payload?.event === 'telemetry_snapshot' && payload?.data) {
    return payload.data;
  }
  return payload || {};
}

export function parseTelemetryPayload(rawData: string): any | null {
  try {
    return JSON.parse(rawData);
  } catch (error) {
    console.error('Failed to parse telemetry message', error);
    return null;
  }
}

/** Pick the first defined value from a list of candidates. */
function pickVal<T>(...candidates: Array<T | undefined | null>): T {
  for (const c of candidates) {
    if (c !== undefined && c !== null) return c as T;
  }
  return candidates[candidates.length - 1] as T;
}

/** Field mapping: [snakeKey, camelKey, snapshotKey] */
const SNAPSHOT_FIELD_MAP: Array<[string, keyof TelemetrySnapshot, keyof TelemetrySnapshot]> = [
  ['active_model',              'activeModel',            'activeModel'],
  ['vector_index_count',        'vectorIndexCount',       'vectorIndexCount'],
  ['vector_query_latency_ms',   'vectorQueryLatencyMs',   'vectorQueryLatencyMs'],
  ['gating_daily_used_inr',     'gatingDailyUsedInr',     'gatingDailyUsedInr'],
  ['gating_daily_cap_inr',      'gatingDailyCapInr',      'gatingDailyCapInr'],
  ['uptime_seconds',            'uptime',                 'uptime'],
  ['prompt_tokens',             'promptTokens',           'promptTokens'],
  ['completion_tokens',         'completionTokens',       'completionTokens'],
  ['total_tokens',              'totalTokens',            'totalTokens'],
  ['cost_usd',                  'costUsd',                'costUsd'],
  ['cost_inr',                  'costInr',                'costInr'],
  ['cache_hit_ratio',           'cacheHitRatio',          'cacheHitRatio'],
];

export function mergeTelemetrySnapshot(prev: TelemetrySnapshot, rawPayload: any): TelemetrySnapshot {
  const data = extractTelemetryData(rawPayload);
  const next = { ...prev };
  for (const [snake, camel, key] of SNAPSHOT_FIELD_MAP) {
    (next as any)[key] = pickVal(data[snake], data[camel], prev[key]);
  }
  return next as TelemetrySnapshot;
}

export function mapEventsToSubagents(events: any[]): Array<SubAgentRecord & { name: string }> {
  if (!Array.isArray(events)) return [];
  const map = new Map<string, SubAgentRecord & { name: string }>();

  for (const e of events) {
    if (!e) continue;
    const isTargetEvent =
      e.event === 'tool_execution_start' ||
      e.event === 'tool_execution_complete' ||
      e.event === 'tool_execution_end' ||
      e.event === 'agent_status' ||
      (typeof e.method === 'string' && e.method.startsWith('tool.'));

    if (!isTargetEvent) continue;

    const name = e.tool || e.agent || e.from || (e.method ? e.method.replace('tool.', '') : 'worker');
    const existing = map.get(name);

    let rawStatus = e.status;
    if (!rawStatus) {
      if (e.event === 'tool_execution_complete' || e.event === 'tool_execution_end') {
        rawStatus = 'completed';
      } else {
        rawStatus = 'active';
      }
    }

    const incomingStatus = String(rawStatus).toLowerCase();
    const existingStatus = String(existing?.status || '').toLowerCase();

    // Preserve 'completed' status over 'active'
    let status = rawStatus;
    if (existingStatus === 'completed' && incomingStatus === 'active') {
      status = existing!.status;
    }

    const latency_ms = Number(e.params?.latency_ms ?? e.latency_ms ?? existing?.latency_ms ?? 0);

    const record: SubAgentRecord & { name: string } = {
      name,
      agent_id: e.agent_id || existing?.agent_id || name,
      role: e.role || existing?.role || 'Helper',
      tool_invoked: e.tool_invoked || existing?.tool_invoked || name,
      action_taken: e.action_taken || existing?.action_taken || status,
      status: status,
      output_summary: e.output_summary || existing?.output_summary || `${status === 'completed' ? 'Finished' : 'Working on'}: ${name.replace(/_/g, ' ')}`,
      latency_ms,
      confidence_score: e.confidence_score ?? e.params?.confidence_score ?? existing?.confidence_score,
    };

    map.set(name, record);
  }

  return Array.from(map.values());
}
