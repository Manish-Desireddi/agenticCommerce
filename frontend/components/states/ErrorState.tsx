'use client';

import React from 'react';
import { AlertCircle, RefreshCw, XCircle, ShieldAlert, ChevronDown, ChevronUp } from 'lucide-react';

interface ErrorStateProps {
  title?: string;
  message: string;
  code?: string;
  onRetry?: () => void;
  details?: string;
  type?: 'banner' | 'card' | 'inline';
}

const InlineFieldError: React.FC<{ message: string }> = ({ message }) => {
  return (
    <div className="flex items-center gap-1.5 text-xs text-red-400 mt-1 animate-slide-down">
      <AlertCircle className="w-3.5 h-3.5 shrink-0" />
      <span>{message}</span>
    </div>
  );
};

export const ErrorState: React.FC<ErrorStateProps> = ({
  title = 'Operation Encountered an Alert',
  message,
  code,
  onRetry,
  details,
  type = 'banner'
}) => {
  const [showDetails, setShowDetails] = React.useState(false);

  if (type === 'inline') {
    return (
      <div className="p-3 rounded-[5px] bg-[#1E1E1E] border border-[#DC2626] text-[#FAFAFA] text-xs flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <AlertCircle className="w-4 h-4 shrink-0 text-[#DC2626]" />
          <span>{message}</span>
        </div>
        {onRetry && (
          <button
            onClick={onRetry}
            className="font-semibold underline hover:text-[#FAFAFA] text-white transition-colors cursor-pointer"
          >
            Retry
          </button>
        )}
      </div>
    );
  }

  return (
    <div className="blade-card p-5 border-[#DC2626] bg-blade-surface text-blade-high-contrast flex flex-col gap-3">
      <div className="flex flex-col sm:flex-row sm:items-start justify-between gap-3">
        <div className="flex items-start gap-3">
          <div className="p-2 rounded-[5px] bg-[#DC2626] text-white font-bold border-transparent mt-0.5">
            <ShieldAlert className="w-5 h-5" />
          </div>
          <div>
            <div className="flex flex-wrap items-center gap-2">
              <h4 className="text-sm font-bold text-blade-high-contrast font-sans">{title}</h4>
              {code && (
                <span className="text-[10px] font-mono font-semibold px-2 py-0.5 rounded-[4px] bg-[#DC2626] text-white font-bold border-transparent">
                  {code}
                </span>
              )}
            </div>
            <p className="text-xs text-blade-text-secondary mt-1 leading-relaxed">
              {message}
            </p>
          </div>
        </div>

        {onRetry && (
          <button
            onClick={onRetry}
            className="flex items-center justify-center gap-1.5 px-3 py-1.5 rounded-[5px] bg-[#DC2626] hover:bg-[#B91C1C] text-white font-bold text-xs border border-transparent transition-all active:scale-95 shrink-0 w-full sm:w-auto cursor-pointer"
          >
            <RefreshCw className="w-3.5 h-3.5" />
            <span>Retry</span>
          </button>
        )}
      </div>

      {details && (
        <div className="pt-2 border-t border-blade-border">
          <button
            onClick={() => setShowDetails(!showDetails)}
            className="flex items-center gap-1 text-[11px] font-mono text-blade-muted hover:text-blade-high-contrast transition-colors"
          >
            <span>Technical Telemetry</span>
            {showDetails ? <ChevronUp className="w-3 h-3" /> : <ChevronDown className="w-3 h-3" />}
          </button>
          {showDetails && (
            <pre className="mt-2 p-2.5 rounded-[5px] bg-blade-interactive-surface border border-blade-border text-[10px] font-mono text-blade-high-contrast overflow-x-auto whitespace-pre-wrap">
              {details}
            </pre>
          )}
        </div>
      )}
    </div>
  );
};

export { InlineFieldError };
