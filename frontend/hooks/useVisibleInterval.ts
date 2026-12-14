'use client';

import { useEffect, useRef } from 'react';

/**
 * Polls `callback` every `delayMs`, but only while `enabled` and the tab is visible, and refreshes once when the
 * tab becomes visible again. Background polling from hidden tabs and closed panels is what exhausted the
 * per-user rate limit (about 150 swarm-stats calls from one idle tab).
 */
export function useVisibleInterval(callback: () => void, delayMs: number, enabled: boolean = true) {
  const saved = useRef(callback);
  saved.current = callback;

  useEffect(() => {
    if (!enabled || typeof document === 'undefined') return;

    let timer: ReturnType<typeof setInterval> | null = null;
    const start = () => {
      if (timer) return;
      timer = setInterval(() => saved.current(), delayMs);
    };
    const stop = () => {
      if (timer) clearInterval(timer);
      timer = null;
    };
    const onVisibility = () => {
      if (document.visibilityState === 'visible') {
        saved.current();
        start();
      } else {
        stop();
      }
    };

    saved.current();
    if (document.visibilityState === 'visible') start();
    document.addEventListener('visibilitychange', onVisibility);
    return () => {
      stop();
      document.removeEventListener('visibilitychange', onVisibility);
    };
  }, [delayMs, enabled]);
}
