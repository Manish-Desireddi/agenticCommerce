'use client';

import React, { useEffect, useState, useCallback } from 'react';
import { AlertTriangle, CheckCircle2, PackageX, Activity, RefreshCw } from 'lucide-react';
import { authFetch } from '@/utils/apiConfig';

export interface StockValidatorProps {
  productId: string;
  initialStock?: number;
  initialInStock?: boolean;
  onStatusChange?: (isAvailable: boolean) => void;
}

export const StockValidator: React.FC<StockValidatorProps> = ({
  productId,
  initialStock,
  initialInStock,
  onStatusChange,
}) => {
  const [stockInfo, setStockInfo] = useState<any>(() => {
    if (initialStock !== undefined) {
      return {
        status: 'success',
        available_stock: initialStock,
        total_stock: initialStock,
        active_locks: 0,
        low_stock_warning: initialStock > 0 && initialStock <= 3,
      };
    }
    if (initialInStock !== undefined) {
      return {
        status: 'success',
        available_stock: initialInStock ? 10 : 0,
        total_stock: initialInStock ? 10 : 0,
        active_locks: 0,
        low_stock_warning: false,
      };
    }
    return null;
  });
  const [fetchFailed, setFetchFailed] = useState<boolean>(false);
  const [retrying, setRetrying] = useState<boolean>(false);

  useEffect(() => {
    if (onStatusChange) {
      if (initialStock !== undefined) {
        onStatusChange(initialStock > 0);
      } else if (initialInStock !== undefined) {
        onStatusChange(initialInStock);
      }
    }
  }, [initialStock, initialInStock, onStatusChange]);

  const checkStock = useCallback(async () => {
    if (typeof document !== 'undefined' && document.hidden) return;
    const controller = new AbortController();
    const timeoutId = setTimeout(() => controller.abort(), 6000);

    try {
      setRetrying(true);
      const res = await authFetch(`/commerce/product/${productId}/stock`, {
        signal: controller.signal,
      });
      clearTimeout(timeoutId);

      if (res.ok) {
        const data = await res.json();
        if (data && data.status === 'success') {
          setStockInfo(data);
          setFetchFailed(false);
          if (onStatusChange) {
            onStatusChange(data.available_stock > 0);
          }
          return;
        }
      }

      const isKnownAvailable =
        (stockInfo && stockInfo.available_stock > 0) ||
        (initialStock !== undefined && initialStock > 0) ||
        initialInStock === true;

      if (!isKnownAvailable) {
        setFetchFailed(true);
        if (onStatusChange) onStatusChange(false);
      }
    } catch (e) {
      clearTimeout(timeoutId);
      console.debug('Stock fetch error/timeout:', e);
      const isKnownAvailable =
        (stockInfo && stockInfo.available_stock > 0) ||
        (initialStock !== undefined && initialStock > 0) ||
        initialInStock === true;

      if (!isKnownAvailable) {
        setFetchFailed(true);
        if (onStatusChange) onStatusChange(false);
      } else {
        setFetchFailed(false);
        if (onStatusChange) onStatusChange(true);
      }
    } finally {
      setRetrying(false);
    }
  }, [productId, onStatusChange, stockInfo, initialStock, initialInStock]);

  useEffect(() => {
    checkStock();
    const interval = setInterval(checkStock, 60000);

    const handleVisibilityChange = () => {
      if (!document.hidden) checkStock();
    };
    document.addEventListener('visibilitychange', handleVisibilityChange);

    return () => {
      clearInterval(interval);
      document.removeEventListener('visibilitychange', handleVisibilityChange);
    };
  }, [checkStock]);

  if (fetchFailed && !stockInfo) {
    return (
      <div className="flex flex-col gap-2 p-3 bg-[#DC2626] border border-[#DC2626] rounded-[6px] text-xs font-mono">
        <div className="flex items-center justify-between text-red-300">
          <div className="flex items-center gap-1.5">
            <AlertTriangle className="w-4 h-4 text-red-400 shrink-0" />
            <span className="font-semibold">Stock Verification Failed (Inventory Service Offline)</span>
          </div>
          <button
            onClick={() => checkStock()}
            disabled={retrying}
            className="text-red-400 hover:text-red-300 p-1 rounded cursor-pointer disabled:opacity-50"
            title="Retry Live Stock Validation"
            aria-label="Retry stock check"
          >
            <RefreshCw className={`w-3.5 h-3.5 ${retrying ? 'animate-spin' : ''}`} />
          </button>
        </div>
        <p className="text-[11px] text-red-300 font-sans">
          Live inventory could not be confirmed. Purchase is temporarily disabled to prevent unfulfillable orders.
        </p>
        <button
          disabled
          type="button"
          className="w-full py-1.5 px-3 bg-[#141414] border border-[#DC2626] text-[#DC2626] rounded-[4px] text-[11px] font-semibold cursor-not-allowed text-center uppercase tracking-wider"
        >
          Purchase Disabled — Stock Unverified
        </button>
      </div>
    );
  }

  if (!stockInfo) {
    return (
      <div className="flex items-center gap-1.5 text-xs font-mono text-[#A1A1AA] bg-[#141414] border border-[#27272A] px-2.5 py-1 rounded-[4px] animate-pulse">
        <Activity className="w-4 h-4 text-blade-primary-accent" /> Validating Stock...
      </div>
    );
  }

  if (stockInfo.available_stock === 0) {
    return (
      <div className="flex items-center gap-1.5 text-xs font-mono text-red-400 bg-[#DC2626] border border-red-800 px-2.5 py-1 rounded-[4px]">
        <PackageX className="w-4 h-4 text-red-400" /> Out of Stock ({stockInfo.active_locks} locked)
      </div>
    );
  }

  if (stockInfo.low_stock_warning) {
    return (
      <div className="flex items-center gap-1.5 text-xs font-mono text-amber-300 bg-[#D97706] border border-amber-800 px-2.5 py-1 rounded-[4px] animate-pulse">
        <AlertTriangle className="w-4 h-4 text-amber-400" /> Low Stock: Only {stockInfo.available_stock} left
      </div>
    );
  }

  return (
    <div className="flex items-center gap-1.5 text-xs font-mono text-emerald-300 bg-[#059669] border border-emerald-800 px-2.5 py-1 rounded-[4px]">
      <CheckCircle2 className="w-4 h-4 text-emerald-400" /> In Stock &amp; Verified
    </div>
  );
};
