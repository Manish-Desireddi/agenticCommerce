'use client';

import React, { createContext, useContext, useState, useEffect, useCallback } from 'react';
import { toast } from 'sonner';
import { useAuth } from '@/context/AuthContext';
import { getApiEndpoint, authFetch } from '@/utils/apiConfig';

export interface ModelInfo {
  provider_id: string;
  display_name: string;
  context_window: number;
  supports_tool_calling: boolean;
  supports_structured_output: boolean;
  category: string;
}

export interface RuntimeConfig {
  transaction_single_limit_inr: number;
  transaction_daily_cap_inr: number;
  temperature: number;
  max_tokens: number;
  debug: boolean;
  embedding_model?: string;
  llm_model_id?: string;
  active_model_id?: string;
  default_model?: string;
  has_openrouter_key?: boolean;
  masked_key?: string | null;
  openrouter_api_key?: string;
}

export type NetworkCondition = 'online' | 'offline' | 'slow';

interface SecurityModalState {
  isOpen: boolean;
  type: 'permission_denied' | 'session_expired';
  title: string;
  description: string;
}

interface SuccessModalState {
  isOpen: boolean;
  data: any | null;
}

export interface ConfigContextType {
  config: RuntimeConfig;
  availableModels: ModelInfo[];
  isModelSwitching: boolean;
  switchModel: (modelId: string) => Promise<boolean>;
  isLoadingConfig: boolean;
  isSavingConfig: boolean;
  isSettingsOpen: boolean;
  networkCondition: NetworkCondition;
  latencyMs: number | null;
  securityModal: SecurityModalState;
  successModal: SuccessModalState;
  setIsSettingsOpen: (open: boolean) => void;
  updateConfig: (newConfig: Partial<RuntimeConfig>) => Promise<boolean>;
  resetConfig: () => Promise<boolean>;
  singleLimitInr: number;
  dailyCapInr: number;
  setSingleLimitInr: (limit: number) => void;
  setDailyCapInr: (cap: number) => void;
  saveOpenRouterKey: (apiKey: string) => Promise<{ success: boolean; message: string; masked_key?: string }>;
  setLatencyMs: (ms: number | null) => void;
  triggerSecurityModal: (type: 'permission_denied' | 'session_expired', title?: string, desc?: string) => void;
  closeSecurityModal: () => void;
  triggerSuccessModal: (data: any) => void;
  closeSuccessModal: () => void;
  checkBackendHealth: () => Promise<boolean>;
  catalogTotalCount: number;
  architectureTelemetry: any | null;
}


const DEFAULT_CONFIG: RuntimeConfig = {
  transaction_single_limit_inr: 250000,
  transaction_daily_cap_inr: 500000,
  temperature: 0.7,
  max_tokens: 512,
  debug: false,
  active_model_id: 'meta-llama/llama-3.1-70b-instruct',
  default_model: 'meta-llama/llama-3.1-70b-instruct',
  has_openrouter_key: false,
  masked_key: null
};

const ConfigContext = createContext<ConfigContextType | undefined>(undefined);

export const ConfigProvider: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  const { user } = useAuth();
  const [config, setConfig] = useState<RuntimeConfig>(DEFAULT_CONFIG);
  const [availableModels, setAvailableModels] = useState<ModelInfo[]>([]);
  const [isModelSwitching, setIsModelSwitching] = useState<boolean>(false);
  const [isLoadingConfig, setIsLoadingConfig] = useState<boolean>(true);
  const [isSavingConfig, setIsSavingConfig] = useState<boolean>(false);
  const [isSettingsOpen, setIsSettingsOpen] = useState<boolean>(false);
  const [networkCondition, setNetworkCondition] = useState<NetworkCondition>('online');
  const [latencyMs, setLatencyMs] = useState<number | null>(null);
  const [catalogTotalCount, setCatalogTotalCount] = useState<number>(0); // 0 = not loaded yet; never show an invented count
  const [architectureTelemetry, setArchitectureTelemetry] = useState<any | null>(null);

  const fetchCatalogCount = useCallback(async () => {
    try {
      const res = await fetch(getApiEndpoint('/commerce/catalog/count'));
      if (res.ok) {
        const data = await res.json();
        const cnt = Number(data.in_stock_sku_count || data.count || 0);
        if (cnt > 0) {
          setCatalogTotalCount(cnt);
          return;
        }
      }
      const catRes = await fetch(getApiEndpoint('/commerce/catalog?limit=1'));
      if (catRes.ok) {
        const catData = await catRes.json();
        const cnt = Number(catData.in_stock_sku_count || catData.total_count || catData.total || 0);
        if (cnt > 0) setCatalogTotalCount(cnt);
      }
    } catch {
      // Count stays unknown; callers render a placeholder
    }
  }, []);

  const fetchArchitectureTelemetry = useCallback(async () => {
    try {
      const res = await authFetch('/architecture/telemetry');
      if (res.ok) {
        const data = await res.json();
        setArchitectureTelemetry(data);
      }
    } catch {
      // Graceful fallback
    }
  }, []);


  const [securityModal, setSecurityModal] = useState<SecurityModalState>({
    isOpen: false,
    type: 'permission_denied',
    title: '',
    description: ''
  });

  const [successModal, setSuccessModal] = useState<SuccessModalState>({
    isOpen: false,
    data: null
  });

  // Fetch runtime config from backend
  const fetchConfig = useCallback(async () => {
    try {
      const res = await fetch(getApiEndpoint('/config'));
      if (res.ok) {
        const data = await res.json();
        setConfig((prev) => ({
          ...prev,
          transaction_single_limit_inr: data.transaction_single_limit_inr ?? prev.transaction_single_limit_inr,
          transaction_daily_cap_inr: data.transaction_daily_cap_inr ?? prev.transaction_daily_cap_inr,
          temperature: data.temperature ?? prev.temperature,
          max_tokens: data.max_tokens ?? prev.max_tokens,
          debug: data.debug ?? prev.debug,
          embedding_model: data.embedding_model ?? prev.embedding_model,
          llm_model_id: data.llm_model_id ?? prev.llm_model_id,
          active_model_id: data.active_model_id ?? prev.active_model_id,
          default_model: data.default_model ?? prev.default_model,
          has_openrouter_key: data.has_openrouter_key ?? prev.has_openrouter_key,
          masked_key: data.masked_key ?? prev.masked_key
        }));
      }
    } catch (e) {
      console.warn('Backend /config unreachable, using local defaults', e);
    } finally {
      setIsLoadingConfig(false);
    }
  }, []);

  const fetchModels = useCallback(async () => {
    try {
      const res = await authFetch('/models');
      if (res.ok) {
        const data = await res.json();
        if (data.models && data.models.length > 0) {
          setAvailableModels(data.models);
        }
        if (data.active_model_id) {
          setConfig((prev) => ({ ...prev, active_model_id: data.active_model_id }));
        }
      }
    } catch (e) {
      console.warn('Failed to fetch models from API, using default cloud catalog', e);
    }
  }, []);

  const setSingleLimitInr = useCallback((limit: number) => {
    setConfig(prev => ({ ...prev, transaction_single_limit_inr: limit }));
  }, []);

  const setDailyCapInr = useCallback((cap: number) => {
    setConfig(prev => ({ ...prev, transaction_daily_cap_inr: cap }));
  }, []);

  const checkBackendHealth = useCallback(async (): Promise<boolean> => {
    const start = performance.now();
    try {
      const res = await fetch(getApiEndpoint('/health'), {
        method: 'GET',
        cache: 'no-store',
      });
      const duration = Math.round(performance.now() - start);
      setLatencyMs(duration);

      if (res.ok) {
        const data = await res.json();
        if (data.status === 'healthy') {
          setNetworkCondition(duration > 2500 ? 'slow' : 'online');
          if (data.gating_limits) {
            if (typeof data.gating_limits.single_limit_inr === 'number') {
              setSingleLimitInr(data.gating_limits.single_limit_inr);
            }
            if (typeof data.gating_limits.daily_cap_inr === 'number') {
              setDailyCapInr(data.gating_limits.daily_cap_inr);
            }
          }
          return true;
        }
      }

      // Fast-path fallback to O(1) process liveness probe
      const liveRes = await fetch(getApiEndpoint('/health/live'), {
        method: 'GET',
        cache: 'no-store',
      }).catch(() => null);
      if (liveRes && liveRes.ok) {
        setNetworkCondition('online');
        return true;
      }

      setNetworkCondition('offline');
      return false;
    } catch {
      try {
        const liveRes = await fetch(getApiEndpoint('/health/live'), {
          method: 'GET',
          cache: 'no-store',
        });
        if (liveRes.ok) {
          setNetworkCondition('online');
          return true;
        }
      } catch {}
      const duration = Math.round(performance.now() - start);
      setLatencyMs(duration);
      setNetworkCondition('offline');
      return false;
    }
  }, [setSingleLimitInr, setDailyCapInr]);

  // Once per page load. These calls used to share an effect keyed on the signed-in role, so they all ran a
  // second time when sign-in resolved (about 3s of duplicate requests on every page).
  useEffect(() => {
    fetchConfig();
    fetchCatalogCount();
    // Architecture telemetry is fetched by the docs page when it is opened, not on every page load.
    checkBackendHealth();
  }, [fetchConfig, fetchCatalogCount, checkBackendHealth]);

  useEffect(() => {
    if (user?.role === 'merchant_admin') {
      fetchModels();
    }
  }, [fetchModels, user?.role]);

  // Network condition listener
  useEffect(() => {
    const handleOnline = () => setNetworkCondition('online');
    const handleOffline = () => setNetworkCondition('offline');

    window.addEventListener('online', handleOnline);
    window.addEventListener('offline', handleOffline);

    if (typeof navigator !== 'undefined' && !navigator.onLine) {
      setNetworkCondition('offline');
    }

    return () => {
      window.removeEventListener('online', handleOnline);
      window.removeEventListener('offline', handleOffline);
    };
  }, []);

  const switchModel = async (modelId: string): Promise<boolean> => {
    setIsModelSwitching(true);
    try {
      const res = await authFetch('/models/active', {
        method: 'PATCH',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ model_id: modelId })
      });
      if (res.ok) {
        const data = await res.json();
        setConfig((prev) => ({
          ...prev,
          active_model_id: data.active_model?.provider_id || modelId
        }));
        setIsModelSwitching(false);
        toast.success(`Active LLM model switched to ${data.active_model?.display_name || modelId}`);
        return true;
      } else {
        const err = await res.json().catch(() => ({}));
        toast.error(err.detail || 'Failed to switch active model on server.');
        setIsModelSwitching(false);
        return false;
      }
    } catch (e: any) {
      console.error('Model switch failed via API:', e);
      toast.error('Network error: Unable to switch model on server.');
      setIsModelSwitching(false);
      return false;
    }
  };

  // Update config
  const updateConfig = async (newFields: Partial<RuntimeConfig>): Promise<boolean> => {
    setIsSavingConfig(true);
    try {
      const res = await authFetch('/config', {
        method: 'PATCH',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(newFields)
      });
      if (res.ok) {
        const data = await res.json();
        setConfig((prev) => ({
          ...prev,
          ...data.active_config
        }));
        setIsSavingConfig(false);
        toast.success('Configuration successfully updated.');
        return true;
      } else {
        const err = await res.json().catch(() => ({}));
        toast.error(err.detail || 'Server rejected configuration update.');
        setIsSavingConfig(false);
        return false;
      }
    } catch (e: any) {
      console.error('Failed to update config on backend', e);
      toast.error('Network error: Could not persist configuration to server.');
      setIsSavingConfig(false);
      return false;
    }
  };

  // Reset config
  const resetConfig = async (): Promise<boolean> => {
    setIsSavingConfig(true);
    try {
      const res = await fetch(getApiEndpoint('/config/reset'), { method: 'POST' });
      if (res.ok) {
        const data = await res.json();
        setConfig((prev) => ({
          ...prev,
          ...data.active_config,
          active_model_id: 'meta-llama/llama-3.1-70b-instruct'
        }));
        setIsSavingConfig(false);
        toast.success('Configuration reset to production defaults.');
        return true;
      } else {
        const err = await res.json().catch(() => ({}));
        toast.error(err.detail || 'Server rejected configuration reset.');
        setIsSavingConfig(false);
        return false;
      }
    } catch (e: any) {
      console.error('Failed to reset config on backend', e);
      toast.error('Network error: Could not reset configuration on server.');
      setIsSavingConfig(false);
      return false;
    }
  };

  // Save OpenRouter API key to .env
  const saveOpenRouterKey = async (apiKey: string): Promise<{ success: boolean; message: string; masked_key?: string }> => {
    try {
      const res = await authFetch('/config/openrouter-key', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ openrouter_api_key: apiKey })
      });
      if (res.ok) {
        const data = await res.json();
        const masked = data.masked_key || (apiKey.length > 8 ? `${apiKey.slice(0, 8)}••••••••${apiKey.slice(-4)}` : '••••••••');
        setConfig((prev) => ({
          ...prev,
          has_openrouter_key: true,
          masked_key: masked,
          active_model_id: data.active_model || prev.active_model_id || 'meta-llama/llama-3.1-70b-instruct'
        }));
        toast.success('OpenRouter API key saved to .env');
        return {
          success: true,
          message: data.message || 'OpenRouter API key saved to .env',
          masked_key: masked
        };
      } else {
        const err = await res.json().catch(() => ({}));
        const errMsg = err.detail || 'Failed to persist OpenRouter API key.';
        toast.error(errMsg);
        return {
          success: false,
          message: errMsg
        };
      }
    } catch (e: any) {
      console.error('Error persisting OpenRouter key to backend:', e);
      const errMsg = e.message || 'Network error: Failed to reach backend key persistence endpoint.';
      toast.error(errMsg);
      return {
        success: false,
        message: errMsg
      };
    }
  };

  const triggerSecurityModal = (
    type: 'permission_denied' | 'session_expired',
    title?: string,
    desc?: string
  ) => {
    setSecurityModal({
      isOpen: true,
      type,
      title: title || (type === 'permission_denied' ? 'Permission Gated' : 'Session Expired'),
      description: desc || (type === 'permission_denied'
        ? 'Transaction exceeds authorization boundaries or requires step-up authentication.'
        : 'Your merchant agent session has expired. Re-authenticate to continue.')
    });
  };

  const closeSecurityModal = () => {
    setSecurityModal((prev) => ({ ...prev, isOpen: false }));
  };

  const singleLimitInr = config.transaction_single_limit_inr;
  const dailyCapInr = config.transaction_daily_cap_inr;

  const triggerSuccessModal = (data: any) => {
    setSuccessModal({ isOpen: true, data });
  };

  const closeSuccessModal = () => {
    setSuccessModal({ isOpen: false, data: null });
  };

  return (
    <ConfigContext.Provider
      value={{
        config,
        singleLimitInr,
        dailyCapInr,
        setSingleLimitInr,
        setDailyCapInr,
        availableModels,
        isModelSwitching,
        switchModel,
        isLoadingConfig,
        isSavingConfig,
        isSettingsOpen,
        networkCondition,
        latencyMs,
        securityModal,
        successModal,
        setIsSettingsOpen,
        updateConfig,
        resetConfig,
        saveOpenRouterKey,
        setLatencyMs,
        triggerSecurityModal,
        closeSecurityModal,
        triggerSuccessModal,
        closeSuccessModal,
        checkBackendHealth,
        catalogTotalCount,
        architectureTelemetry,
      }}
    >
      {children}
    </ConfigContext.Provider>
  );
};

export const useConfig = (): ConfigContextType => {
  const context = useContext(ConfigContext);
  if (!context) {
    throw new Error('useConfig must be used within a ConfigProvider');
  }
  return context;
};

