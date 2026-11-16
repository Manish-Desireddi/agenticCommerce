'use client';

import { useState, useEffect } from 'react';

/**
 * Custom hook that defers loading visual states by a configurable debounce delay (default 180ms).
 * Prevents skeleton flicker / visual layout shift on cached or sub-180ms responses.
 * When immediate is true (e.g. initial empty load), returns true immediately without debounce delay.
 */
export function useDelayedLoading(
  isLoading: boolean,
  delayMs: number = 180,
  immediate: boolean = false
): boolean {
  const [showLoading, setShowLoading] = useState<boolean>(() => (immediate && isLoading));

  useEffect(() => {
    if (!isLoading) {
      setShowLoading(false);
      return;
    }

    if (immediate) {
      setShowLoading(true);
      return;
    }

    const timer = setTimeout(() => {
      setShowLoading(true);
    }, delayMs);

    return () => clearTimeout(timer);
  }, [isLoading, delayMs, immediate]);

  return immediate && isLoading ? true : showLoading;
}
