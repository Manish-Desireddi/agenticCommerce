'use client';

import React, { useState, useEffect, useMemo } from 'react';
import Link from 'next/link';
import {
  Sliders,
  Bot,
  Cpu,
  Key,
  Eye,
  EyeOff,
  CheckCircle2,
  Lock,
  Cloud,
  AlertCircle,
  Shield,
  RotateCcw,
  Check,
  Server,
  Database,
  ArrowRight
} from 'lucide-react';
import { useAuth } from '@/context/AuthContext';
import { useConfig } from '@/context/ConfigContext';
import { toast } from 'sonner';
import { authFetch } from '@/utils/apiConfig';
import { formatINR } from '@/utils/formatters';
import { BreadcrumbNav } from '@/components/BreadcrumbNav';
import { PageBanner } from '@/components/PageBanner';
import { AgenticCommerceSpinner } from '@/components/states/LoadingState';

const VERIFIED_FALLBACK_FREE_MODELS = [
  { provider_id: 'meta-llama/llama-3.3-70b-instruct:free', display_name: 'Llama 3.3 70B Instruct (Free)', supports_tool_calling: true, supports_structured_output: true, context_window: 131072, category: 'free', is_free: true },
  { provider_id: 'mistralai/mistral-small-3.2-24b-instruct:free', display_name: 'Mistral Small 3.2 24B (Free)', supports_tool_calling: true, supports_structured_output: true, context_window: 131072, category: 'free', is_free: true },
  { provider_id: 'google/gemini-2.0-flash-exp:free', display_name: 'Gemini 2.0 Flash Exp (Free)', supports_tool_calling: true, supports_structured_output: true, context_window: 1048576, category: 'free', is_free: true },
  { provider_id: 'qwen/qwen-2.5-72b-instruct:free', display_name: 'Qwen 2.5 72B Instruct (Free)', supports_tool_calling: true, supports_structured_output: true, context_window: 32768, category: 'free', is_free: true },
  { provider_id: 'openrouter/free', display_name: 'OpenRouter Free Router (Dynamic)', supports_tool_calling: true, supports_structured_output: true, context_window: 131072, category: 'free', is_free: true },
  { provider_id: 'meta-llama/llama-3.1-70b-instruct', display_name: 'Llama 3.1 70B Instruct (Pro Default)', supports_tool_calling: true, supports_structured_output: true, context_window: 131072, category: 'general', is_free: false },
];

export default function SettingsPage() {
  const { isMerchant } = useAuth();
  const [modelsReady, setModelsReady] = useState(false);
  const {
    config,
    updateConfig,
    resetConfig,
    availableModels,
    isModelSwitching,
    switchModel,
    saveOpenRouterKey,
    catalogTotalCount
  } = useConfig();

  // Shared runtime settings (model, token budget) are operator-only; shoppers get a read-only view.
  const [liveFreeModels, setLiveFreeModels] = useState<any[]>([]);
  const [optimisticModelId, setOptimisticModelId] = useState<string | null>(null);
  const [localMaxTokens, setLocalMaxTokens] = useState<number>(config?.max_tokens ?? 1600);
  const [apiKeyInput, setApiKeyInput] = useState('');
  const [showKey, setShowKey] = useState(false);
  const [isSavingKey, setIsSavingKey] = useState(false);
  const [resetConfirm, setResetConfirm] = useState(false);

  useEffect(() => {
    if (typeof config?.max_tokens === 'number') {
      setLocalMaxTokens(config.max_tokens);
    }
  }, [config?.max_tokens]);

  useEffect(() => {
    let isMounted = true;
    const fetchFreeModels = async () => {
      try {
        const res = await authFetch('/models/openrouter-free');
        if (res.ok) {
          const data = await res.json();
          if (isMounted && data.models && Array.isArray(data.models)) {
            const mapped = data.models.map((m: any) => {
              const baseName = (m.name || m.id || '')
                .replace(/\s*\((free|Free)\)\s*$/i, '')
                .trim();
              return {
                provider_id: m.id,
                display_name: `${baseName} (Free)`,
                supports_tool_calling: true,
                supports_structured_output: true,
                context_window: m.context_length || 131072,
                category: 'free',
                is_free: true,
              };
            });
            setLiveFreeModels(mapped);
          }
        }
      } catch (err) {
        console.warn('Failed to fetch live OpenRouter free models:', err);
      } finally {
        // Render the list once, after the live catalogue has merged, instead of swapping it under the shopper.
        if (isMounted) setModelsReady(true);
      }
    };
    fetchFreeModels();
    return () => { isMounted = false; };
  }, []);

  const mergedModels = useMemo(() => {
    const list = [...(availableModels || [])];
    const seen = new Set(list.map((m: any) => m.provider_id));
    for (const model of liveFreeModels) {
      if (!seen.has(model.provider_id)) {
        list.push(model);
        seen.add(model.provider_id);
      }
    }
    for (const freeModel of VERIFIED_FALLBACK_FREE_MODELS) {
      if (!seen.has(freeModel.provider_id)) {
        list.push(freeModel);
        seen.add(freeModel.provider_id);
      }
    }
    return list;
  }, [availableModels, liveFreeModels]);

  const activeModelId = optimisticModelId || config?.active_model_id || 'meta-llama/llama-3.1-70b-instruct';

  const handleSelectModel = async (modelId: string) => {
    if (!isMerchant) return;
    setOptimisticModelId(modelId);
    try {
      const success = await switchModel(modelId);
      if (!success) {
        setOptimisticModelId(null);
      }
    } catch {
      setOptimisticModelId(null);
    }
  };

  const handleSaveKey = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!apiKeyInput.trim()) return;
    setIsSavingKey(true);
    try {
      const result = await saveOpenRouterKey(apiKeyInput.trim());
      if (result.success) {
        toast.success(result.message || 'OpenRouter API key saved to .env');
        setApiKeyInput('');
      } else {
        toast.error(result.message || 'Failed to persist OpenRouter API key.');
      }
    } catch (err: any) {
      toast.error(err.message || 'Network error communicating with gateway.');
    } finally {
      setIsSavingKey(false);
    }
  };

  const handleReset = () => {
    if (!resetConfirm) {
      setResetConfirm(true);
      setTimeout(() => setResetConfirm(false), 5000);
      return;
    }
    resetConfig();
    setResetConfirm(false);
  };

  const formattedCatalogCount = catalogTotalCount ? catalogTotalCount.toLocaleString('en-IN') : '…';

  return (
    <div className="min-h-dvh bg-blade-base text-blade-high-contrast flex flex-col font-sans">
      <main className="w-full max-w-[94vw] 2xl:max-w-[1680px] mx-auto px-4 sm:px-8 lg:px-12 py-6 space-y-6">
        {/* Breadcrumb Navigation */}
        <BreadcrumbNav items={[{ label: 'Settings & Cloud LLM' }]} />

        {/* Page Banner */}
        <PageBanner
          title="Settings & Cloud LLM"
          description="Choose the model agents use, add your OpenRouter key, and review your spend caps."
          badgeText="System Configuration"
          BadgeIcon={Sliders}
          statsLabel="Catalog SKUs"
          statsValue={`${formattedCatalogCount} Live`}
        >
          <button
            type="button"
            onClick={handleReset}
            className="h-9 px-3.5 rounded-[6px] bg-[#1E1E1E] hover:bg-[#141414] border border-[#27272A] hover:border-[#DC2626] text-xs font-mono text-slate-300 hover:text-rose-400 flex items-center gap-2 transition-colors cursor-pointer"
          >
            <RotateCcw className="w-3.5 h-3.5" />
            <span>{resetConfirm ? 'Click to Confirm Reset' : 'Reset to Defaults'}</span>
          </button>
        </PageBanner>

        {/* Main Content Grid */}
        <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
          {/* Left / Center 2 Columns: Cloud LLM Model Selection */}
          <div className="lg:col-span-2 space-y-6">
            <section className="bg-[#141414] border border-[#27272A] rounded-xl p-6 space-y-5">
              <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2 pb-3 border-b border-[#27272A]">
                <div>
                  <h2 className="text-base font-bold text-[#FAFAFA] flex items-center gap-2">
                    <Bot className="w-4 h-4 text-blade-primary-accent" />
                    Model selector
                  </h2>
                  <p className="text-xs text-[#A1A1AA] mt-1">
                    Select the model the agents use for search, price negotiation and return decisions.
                  </p>
                </div>
                {isModelSwitching && (
                  <span className="self-start sm:self-auto text-[11px] font-mono text-white bg-[#D97706] px-2.5 py-1 rounded-full border border-transparent font-bold flex items-center gap-1.5 shrink-0">
                    <AgenticCommerceSpinner size="sm" /> Switching Model...
                  </span>
                )}
              </div>

              {!isMerchant && (
                <p className="text-xs text-[#A1A1AA] bg-[#1E1E1E] border border-[#27272A] rounded-lg px-3 py-2">
                  The model is shared by every visitor, so only the operator can change it. The highlighted card is the one in use.
                </p>
              )}

              {/* Model Radio Cards Grid */}
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-4" aria-busy={!modelsReady}>
                {!modelsReady && [0, 1, 2, 3].map((i) => <div key={i} className="h-28 rounded-xl border border-[#27272A] bg-[#1E1E1E] animate-pulse" />)}
                {modelsReady && mergedModels.map((model: any) => {
                  const isSelected = activeModelId === model.provider_id;
                  const isFree = model.is_free || model.provider_id.includes(':free') || model.provider_id.startsWith('openrouter/free');
                  const contextK = model.context_window ? Math.round(model.context_window / 1024) : 128;
                  const rawDisplayName = (model.display_name || model.provider_id)
                    .replace(/\s*\((free|Free)\)\s*$/i, '')
                    .replace(/\s*\((pro default|Pro Default)\)\s*$/i, '')
                    .trim();

                  return (
                    <button
                      key={model.provider_id}
                      type="button"
                      disabled={isModelSwitching || !isMerchant}
                      aria-pressed={isSelected}
                      onClick={() => handleSelectModel(model.provider_id)}
                      className={`relative text-left p-4 rounded-xl border transition-all cursor-pointer flex flex-col justify-between space-y-3 group ${
                        isSelected
                          ? 'bg-[#1E1E1E] border-[#0052FF]  ring-1 ring-[#0052FF]'
                          : 'bg-[#1E1E1E] border-[#27272A] hover:border-[#3F3F46] hover:bg-[#262626]'
                      } ${isModelSwitching || !isMerchant ? 'opacity-80 cursor-not-allowed' : ''}`}
                    >
                      <div className="flex items-start justify-between gap-3 w-full">
                        <div className="space-y-1 min-w-0 flex-1">
                          <div className="flex items-center gap-2">
                            <span className="font-bold text-sm text-[#FAFAFA] truncate">
                              {rawDisplayName}
                            </span>
                            {isFree ? (
                              <span className="text-[10px] font-mono font-bold text-[#A1A1AA] bg-[#0A0A0A] border border-[#27272A] px-2 py-0.5 rounded-full shrink-0">
                                Free Tier
                              </span>
                            ) : (
                              <span className="text-[10px] font-mono font-bold text-[#A1A1AA] bg-[#0A0A0A] border border-[#27272A] px-2 py-0.5 rounded-full shrink-0">
                                Pro
                              </span>
                            )}
                          </div>
                          <p className="text-[11px] font-mono text-[#A1A1AA] truncate">
                            {model.provider_id}
                          </p>
                        </div>

                        <div className="shrink-0 mt-0.5">
                          {isSelected ? (
                            <div className="w-5 h-5 rounded-full bg-[#0052FF] text-white flex items-center justify-center">
                              <Check className="w-3.5 h-3.5 stroke-[3]" />
                            </div>
                          ) : (
                            <div className="w-5 h-5 rounded-full border border-[#27272A] group-hover:border-[#0052FF] transition-colors" />
                          )}
                        </div>
                      </div>

                      {/* Capabilities Slate Fills */}
                      <div className="flex flex-wrap items-center gap-1.5 pt-1">
                        {model.supports_tool_calling && (
                          <span className="text-[10px] font-mono text-[#A1A1AA] bg-[#0A0A0A] border border-[#27272A] px-2 py-0.5 rounded">
                            ReAct Tool Calling
                          </span>
                        )}
                        {model.supports_structured_output && (
                          <span className="text-[10px] font-mono text-[#A1A1AA] bg-[#0A0A0A] border border-[#27272A] px-2 py-0.5 rounded">
                            Pydantic JSON
                          </span>
                        )}
                        <span className="text-[10px] font-mono text-[#A1A1AA] bg-[#0A0A0A] border border-[#27272A] px-2 py-0.5 rounded">
                          {contextK}k Context
                        </span>
                      </div>
                    </button>
                  );
                })}
              </div>

              <div className="p-3.5 rounded-lg bg-[#0A0A0A] border border-[#27272A] text-xs text-[#A1A1AA] flex items-start gap-2.5">
                <Cpu className="w-4 h-4 text-blade-primary-accent shrink-0 mt-0.5" />
                <div className="leading-relaxed font-sans">
                  Default: <strong className="text-[#FAFAFA]">meta-llama/llama-3.1-70b-instruct</strong> for complex statutory policy evaluation, margin optimization, and multi-turn price negotiations. Free tier models auto-route with high-speed token generation and 0 API cost.
                </div>
              </div>
            </section>

            {/* Max Output Tokens Card */}
            <section className="bg-[#141414] border border-[#27272A] rounded-xl p-6 space-y-4">
              <div className="flex items-center justify-between pb-3 border-b border-[#27272A]">
                <div>
                  <h3 className="text-sm font-bold text-[#FAFAFA]">
                    Max Output Tokens
                  </h3>
                  <p className="text-xs text-[#A1A1AA] mt-0.5">
                    Maximum token limit reserved for agent JSON schema generations and multi-hop plans.
                  </p>
                </div>
                <span className="font-mono text-sm font-bold text-blade-primary-accent px-3 py-1 rounded bg-[#1E1E1E] border border-[#27272A]">
                  {localMaxTokens} tokens
                </span>
              </div>
              <div className="pt-2">
                <input
                  type="range"
                  min="512"
                  max="4096"
                  step="64"
                  value={localMaxTokens}
                  disabled={!isMerchant}
                  title={isMerchant ? undefined : 'Only the operator can change the shared token budget'}
                  onChange={(e) => setLocalMaxTokens(Number(e.target.value))}
                  onMouseUp={() => updateConfig({ max_tokens: localMaxTokens })}
                  onTouchEnd={() => updateConfig({ max_tokens: localMaxTokens })}
                  onKeyUp={() => updateConfig({ max_tokens: localMaxTokens })}
                  className="w-full h-1.5 bg-[#27272A] accent-[#0052FF] rounded-lg appearance-none cursor-pointer focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#0052FF]"
                />
                <div className="flex justify-between text-[10px] font-mono text-[#A1A1AA] mt-1.5">
                  <span>512 tokens (Concise)</span>
                  <span>1,600 (Balanced)</span>
                  <span>4,096 tokens (Exhaustive)</span>
                </div>
              </div>
            </section>
          </div>

          {/* Right Column: Credentials & Spend Limits */}
          <div className="space-y-6">
            {/* OpenRouter Cloud API Credentials Card */}
            <section className="bg-[#141414] border border-[#27272A] rounded-xl p-6 space-y-4">
              <div className="flex items-center justify-between pb-3 border-b border-[#27272A]">
                <h3 className="text-sm font-bold text-[#FAFAFA] flex items-center gap-2">
                  <Cloud className="w-4 h-4 text-blade-primary-accent" />
                  OpenRouter Credentials
                </h3>
                {config?.has_openrouter_key || config?.masked_key ? (
                  <span className="text-[10px] font-mono font-bold text-[#ECFDF5] bg-[#059669] px-2.5 py-1 rounded-full border border-[#059669] flex items-center gap-1.5">
                    <CheckCircle2 className="w-3 h-3 text-[#34D399]" /> Active Key
                  </span>
                ) : (
                  <span className="text-[10px] font-mono font-bold text-[#FDE68A] bg-[#D97706] px-2.5 py-1 rounded-full border border-[#D97706] flex items-center gap-1.5">
                    <Lock className="w-3 h-3 text-[#FBBF24]" /> Key Required
                  </span>
                )}
              </div>

              {config?.masked_key ? (
                <div className="flex items-center justify-between px-3 py-2 rounded-lg bg-[#1E1E1E] border border-[#27272A] font-mono text-xs">
                  <span className="text-[#A1A1AA]">Current Key:</span>
                  <span className="font-bold text-[#FAFAFA]">{config.masked_key}</span>
                </div>
              ) : config?.has_openrouter_key ? (
                <p className="px-3 py-2 rounded-lg bg-[#1E1E1E] border border-[#27272A] text-xs text-[#A1A1AA]">
                  This demo runs on a shared key. Add your own below to use your OpenRouter credits instead.
                </p>
              ) : null}

              <form onSubmit={handleSaveKey} className="space-y-3">
                <div className="space-y-1.5">
                  <label className="text-xs font-semibold text-[#A1A1AA]">
                    OpenRouter API Key
                  </label>
                  <div className="relative flex items-center">
                    <input
                      type={showKey ? 'text' : 'password'}
                      value={apiKeyInput}
                      onChange={(e) => setApiKeyInput(e.target.value)}
                      placeholder="sk-or-v1-..."
                      className="w-full bg-[#1E1E1E] font-mono text-xs text-[#FAFAFA] placeholder-slate-500 pl-3 pr-10 py-2.5 border border-[#27272A] rounded-lg focus:outline-none focus:ring-1 focus:ring-[#0052FF] focus:border-[#0052FF]"
                    />
                    <button
                      type="button"
                      onClick={() => setShowKey(!showKey)}
                      className="absolute right-2 text-slate-400 hover:text-slate-200 p-1 cursor-pointer"
                      title={showKey ? 'Hide key' : 'Show key'}
                    >
                      {showKey ? <EyeOff className="w-4 h-4" /> : <Eye className="w-4 h-4" />}
                    </button>
                  </div>
                </div>

                <button
                  type="submit"
                  disabled={isSavingKey || !apiKeyInput.trim()}
                  className="w-full h-10 rounded-lg bg-[#0052FF] hover:bg-[#0043D1] disabled:opacity-50 text-white font-semibold text-xs flex items-center justify-center gap-2 transition-colors cursor-pointer"
                >
                  {isSavingKey ? (
                    <>
                      <AgenticCommerceSpinner size="sm" />
                      <span>Encrypting &amp; Persisting...</span>
                    </>
                  ) : (
                    <>
                      <Key className="w-4 h-4" />
                      <span>Save &amp; Activate API Key</span>
                    </>
                  )}
                </button>
              </form>

              <div className="flex items-center gap-2 text-[11px] text-[#A1A1AA] font-mono pt-1">
                <Lock className="w-3.5 h-3.5 text-emerald-400 shrink-0" />
                <span>Stored encrypted (AES-256-GCM) on the server and never kept in your browser.</span>
              </div>
            </section>

            {/* Autonomous Agent Spend Mandate Card */}
            <section className="bg-[#141414] border border-[#27272A] rounded-xl p-6 space-y-4">
              <div className="flex items-center justify-between pb-3 border-b border-[#27272A]">
                <h3 className="text-sm font-bold text-[#FAFAFA] flex items-center gap-2">
                  <Shield className="w-4 h-4 text-emerald-400" />
                  Spend Mandate Limits
                </h3>
                <span className="text-[10px] font-mono font-bold text-[#ECFDF5] bg-[#059669] px-2.5 py-1 rounded-full border border-[#059669]">
                  PostgreSQL Synced
                </span>
              </div>

              <div className="space-y-3 font-mono text-xs">
                <div className="flex justify-between items-center p-3 rounded-lg bg-[#1E1E1E] border border-[#27272A]">
                  <span className="text-[#A1A1AA]">Single Execution Ceiling:</span>
                  <span className="font-bold text-[#FAFAFA] text-sm">
                    ₹{formatINR(config?.transaction_single_limit_inr || 250000)}
                  </span>
                </div>
                <div className="flex justify-between items-center p-3 rounded-lg bg-[#1E1E1E] border border-[#27272A]">
                  <span className="text-[#A1A1AA]">Daily Spend Hard Cap:</span>
                  <span className="font-bold text-[#FAFAFA] text-sm">
                    ₹{formatINR(config?.transaction_daily_cap_inr || 500000)}
                  </span>
                </div>
              </div>

              <p className="text-xs text-[#A1A1AA] leading-relaxed">
                Orders above the single-order limit need a one-time code (OTP) step-up before the order is created.
              </p>

              <Link
                href="/profile"
                className="inline-flex items-center gap-2 text-xs font-semibold text-[#0052FF] hover:underline pt-1"
              >
                <span>Adjust Mandates &amp; Security on Profile Page</span>
                <ArrowRight className="w-3.5 h-3.5" />
              </Link>
            </section>

            {/* Architectural Standards Overview */}
            <section className="bg-[#141414] border border-[#27272A] rounded-xl p-6 space-y-3">
              <h3 className="text-sm font-bold text-[#FAFAFA] flex items-center gap-2">
                <Server className="w-4 h-4 text-blade-primary-accent" />
                Live Architecture State
              </h3>
              <div className="space-y-2 text-xs font-mono">
                <div className="flex justify-between py-1 border-b border-[#27272A]">
                  <span className="text-[#A1A1AA]">Total SKUs</span>
                  <span className="font-bold text-[#FAFAFA]">{formattedCatalogCount}</span>
                </div>
                <div className="flex justify-between py-1 border-b border-[#27272A]">
                  <span className="text-[#A1A1AA]">Retrieval</span>
                  <span className="font-bold text-[#FAFAFA]">pgvector + FTS</span>
                </div>
                <div className="flex justify-between py-1 border-b border-[#27272A]">
                  <span className="text-[#A1A1AA]">Swarm Agents</span>
                  <span className="font-bold text-[#FAFAFA]">6 ReAct Agents</span>
                </div>
                <div className="flex justify-between py-1">
                  <span className="text-[#A1A1AA]">Security Guardrail</span>
                  <span className="font-bold text-emerald-400">Strict PII Masking</span>
                </div>
              </div>
            </section>
          </div>
        </div>
      </main>
    </div>
  );
}
