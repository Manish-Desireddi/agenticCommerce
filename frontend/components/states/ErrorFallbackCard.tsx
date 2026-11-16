'use client';

import React, { useState, useEffect } from 'react';
import { AlertCircle, RotateCcw } from 'lucide-react';

interface ErrorFallbackCardProps {
  title?: string;
  description?: string;
  errorMessage?: string;
  buttonText?: string;
  onReset: () => void;
  cardClassName?: string;
  buttonClassName?: string;
  buttonStyle?: React.CSSProperties;
}

export function ErrorFallbackCard({
  title = 'Something went wrong',
  description = 'We encountered a momentary glitch while loading this page. Our team has been notified and no data was lost.',
  errorMessage,
  buttonText = 'Try Again',
  onReset,
  cardClassName = 'blade-card p-8 max-w-lg w-full text-center space-y-6',
  buttonClassName = 'blade-btn-primary w-full flex items-center justify-center gap-2',
  buttonStyle,
}: ErrorFallbackCardProps) {
  const [isDebugMode, setIsDebugMode] = useState(false);

  useEffect(() => {
    if (typeof window !== 'undefined') {
      const params = new URLSearchParams(window.location.search);
      const debugParam = params.get('debug') === '1' || params.get('debug') === 'true';
      const storageDebug = localStorage.getItem('agentic_dev_mode') === 'true' || localStorage.getItem('agentic_dev_mode') === '1';
      setIsDebugMode(debugParam || storageDebug);
    }
  }, []);

  return (
    <div className={cardClassName}>
      <div className="w-16 h-16 bg-blade-error-subtle text-blade-error rounded-full flex items-center justify-center mx-auto mb-2">
        <AlertCircle className="w-8 h-8" />
      </div>
      <div className="space-y-2">
        <h2 className="text-2xl font-bold text-blade-text-primary">{title}</h2>
        <p className="text-blade-text-secondary text-sm leading-relaxed">{description}</p>
      </div>

      {isDebugMode && errorMessage && (
        <div className="bg-blade-canvas-elevated p-4 rounded-blade-md border border-blade-canvas-border text-left overflow-auto max-h-32 text-xs text-blade-text-muted font-mono">
          <span className="font-bold text-blade-error block mb-1">Developer Diagnostic:</span>
          {errorMessage}
        </div>
      )}

      <button
        onClick={onReset}
        className={buttonClassName}
        style={buttonStyle}
      >
        <RotateCcw className="w-4 h-4" />
        {buttonText}
      </button>
    </div>
  );
}
