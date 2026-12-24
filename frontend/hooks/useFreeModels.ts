'use client';

import { useCallback, useEffect, useState } from 'react';
import { authFetch, MODEL_STORAGE_KEY } from '@/utils/authFetch';

export interface FreeModel {
  id: string;
  name: string;
  context_length: number;
  json_mode: boolean;
  busy_for_s: number;
}

interface FreeModelsResponse {
  default_id: string;
  models: FreeModel[];
  daily_allowance_used_up?: boolean;
}

const CHANGE_EVENT = 'agentic-model-change';
const ROUTER_ID = 'openrouter/free';

function readStoredModel(): string | null {
  if (typeof window === 'undefined') return null;
  return localStorage.getItem(MODEL_STORAGE_KEY);
}

/** Free OpenRouter models the visitor can pick from. The pick is stored locally and sent as X-Model-Id. */
export function useFreeModels() {
  const [models, setModels] = useState<FreeModel[]>([]);
  const [defaultId, setDefaultId] = useState<string>(ROUTER_ID);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [failed, setFailed] = useState(false);
  const [allowanceUsedUp, setAllowanceUsedUp] = useState(false);

  const load = useCallback(async () => {
    try {
      const res = await authFetch('/models/free');
      if (!res.ok) throw new Error(String(res.status));
      const data: FreeModelsResponse = await res.json();
      setModels(data.models);
      setDefaultId(data.default_id);
      setAllowanceUsedUp(Boolean(data.daily_allowance_used_up));
      setFailed(false);
      // A stored pick that OpenRouter no longer lists would only produce errors; fall back to the default.
      const stored = readStoredModel();
      if (stored && !data.models.some((m) => m.id === stored)) {
        localStorage.removeItem(MODEL_STORAGE_KEY);
        setSelectedId(null);
      }
    } catch {
      setFailed(true);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    // Read after mount so the server render and the first client render agree.
    setSelectedId(readStoredModel());
    void load();
    const sync = () => setSelectedId(readStoredModel());
    window.addEventListener(CHANGE_EVENT, sync);
    window.addEventListener('storage', sync);
    return () => {
      window.removeEventListener(CHANGE_EVENT, sync);
      window.removeEventListener('storage', sync);
    };
  }, [load]);

  const select = useCallback((id: string | null) => {
    if (id) localStorage.setItem(MODEL_STORAGE_KEY, id);
    else localStorage.removeItem(MODEL_STORAGE_KEY);
    setSelectedId(id);
    window.dispatchEvent(new Event(CHANGE_EVENT));
  }, []);

  const activeId = selectedId ?? defaultId;
  const active = models.find((m) => m.id === activeId);
  return { models, selectedId, activeId, activeName: active?.name ?? null, select, reload: load, loading, failed, allowanceUsedUp };
}
