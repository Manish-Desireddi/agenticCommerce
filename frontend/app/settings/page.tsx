'use client';

import React, { useState, useEffect } from 'react';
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
import { useFreeModels } from '@/hooks/useFreeModels';

export default function SettingsPage() {
  const { isMerchant } = useAuth();
  const {
    config,
    updateConfig,
    resetConfig,
    saveOpenRouterKey,
    catalogTotalCount
  } = useConfig();

  // The model pick is per visitor (stored in this browser, sent as X-Model-Id); the token budget stays operator-only.
  const { models: freeModels, activeId: activeModelId, selectedId, select: selectModel, reload: reloadModels, loading: modelsLoading, failed: modelsFailed } = useFreeModels();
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
        <BreadcrumbNav items={[{ label: 'Settings & AI model' }]} />

        {/* Page Banner */}
        <PageBanner
          title="Settings & AI model"
          description="Pick the free AI model that answers your searches, offers and returns, and review your spend limits."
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
            <section id="ai-model" className="bg-[#141414] border border-[#27272A] rounded-xl p-6 space-y-5">
              <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2 pb-3 border-b border-[#27272A]">
                <div>
                  <h2 className="text-base font-bold text-[#FAFAFA] flex items-center gap-2">
                    <Bot className="w-4 h-4 text-blade-primary-accent" />
                    AI model
                  </h2>
                  <p className="text-xs text-[#A1A1AA] mt-1">
                    Pick the model that answers your searches, price offers and return requests. Your choice applies only to you, in this browser.
                  </p>
                </div>
                {selectedId && (
                  <button
                    type="button"
                    onClick={() => selectModel(null)}
                    className="self-start sm:self-auto min-h-[44px] sm:min-h-0 text-xs text-[#A1A1AA] hover:text-[#FAFAFA] underline shrink-0 cursor-pointer"
                  >
                    Use the default
                  </button>
                )}
              </div>

              {modelsFailed && freeModels.length === 0 ? (
                <p className="text-xs text-[#A1A1AA] bg-[#1E1E1E] border border-[#27272A] rounded-lg px-3 py-2">
                  The model list could not be loaded.{' '}
                  <button type="button" onClick={() => void reloadModels()} className="underline hover:text-[#FAFAFA] cursor-pointer">
                    Try again
                  </button>
                </p>
              ) : (
                <div role="radiogroup" aria-label="AI model" aria-busy={modelsLoading} className="grid grid-cols-1 sm:grid-cols-2 gap-4">
                  {modelsLoading && [0, 1, 2, 3].map((i) => <div key={i} className="h-24 rounded-xl border border-[#27272A] bg-[#1E1E1E] animate-pulse" />)}
                  {!modelsLoading && freeModels.map((model) => {
                    const isSelected = activeModelId === model.id;
                    const busy = model.busy_for_s > 0;
                    const name = model.name.replace(/\s*\(free\)\s*$/i, '');
                    const contextK = Math.round((model.context_length || 0) / 1000);
                    return (
                      <button
                        key={model.id}
                        type="button"
                        role="radio"
                        aria-checked={isSelected}
                        onClick={() => selectModel(model.id)}
                        className={`relative text-left p-4 rounded-xl border transition-colors cursor-pointer flex flex-col justify-between gap-3 group ${
                          isSelected
                            ? 'bg-[#1E1E1E] border-[#0052FF] ring-1 ring-[#0052FF]'
                            : 'bg-[#1E1E1E] border-[#27272A] hover:border-[#3F3F46] hover:bg-[#262626]'
                        }`}
                      >
                        <div className="flex items-start justify-between gap-3 w-full">
                          <div className="space-y-1 min-w-0 flex-1">
                            <span className="block font-bold text-sm text-[#FAFAFA] break-words">{name}</span>
                            <span className="block text-[11px] font-mono text-[#A1A1AA] break-all">{model.id}</span>
                          </div>
                          <div className="shrink-0 mt-0.5">
                            {isSelected ? (
                              <div className="w-5 h-5 rounded-full bg-[#0052FF] text-white flex items-center justify-center">
                                <Check className="w-3.5 h-3.5 stroke-[3]" />
                              </div>
                            ) : (
                              <div className="w-5 h-5 rounded-full border border-[#3F3F46] group-hover:border-[#0052FF] transition-colors" />
                            )}
                          </div>
                        </div>
                        <div className="flex flex-wrap items-center gap-1.5">
                          {model.id === 'openrouter/free' && (
                            <span className="text-[10px] font-semibold text-[#DBEAFE] bg-[#0035A8] px-2 py-0.5 rounded">Recommended</span>
                          )}
                          {busy && (
                            <span className="text-[10px] font-semibold text-[#FDE68A] bg-[#78350F] px-2 py-0.5 rounded">Busy, about {Math.ceil(model.busy_for_s)}s</span>
                          )}
                          {!model.json_mode && (
                            <span className="text-[10px] text-[#A1A1AA] bg-[#0A0A0A] border border-[#27272A] px-2 py-0.5 rounded" title="This model may not follow the reply format price offers need, so offers can fail more often.">
                              Offers may fail
                            </span>
                          )}
                          {contextK > 0 && (
                            <span className="text-[10px] text-[#A1A1AA] bg-[#0A0A0A] border border-[#27272A] px-2 py-0.5 rounded">
                              Reads up to {contextK}k tokens
                            </span>
                          )}
                        </div>
                      </button>
                    );
                  })}
                </div>
              )}

              <div className="p-3.5 rounded-lg bg-[#0A0A0A] border border-[#27272A] text-xs text-[#A1A1AA] flex items-start gap-2.5">
                <Cpu className="w-4 h-4 text-blade-primary-accent shrink-0 mt-0.5" />
                <p className="leading-relaxed">
                  Only free models are offered. Every visitor shares one free request limit, so a model can be busy for a short time; pick another one or try again shortly.
                  The default, <strong className="text-[#FAFAFA]">Free Models Router</strong>, sends each request to whichever free model is available.
                </p>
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
