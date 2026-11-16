'use client';

import { useLayoutEffect, useEffect } from 'react';

const useIsomorphicLayoutEffect = typeof window !== 'undefined' ? useLayoutEffect : useEffect;

let lockCount = 0;
let origOverflow = '';
let origHtmlOverflow = '';

/**
 * useBodyScrollLock
 * Ref-counted body scroll lock hook to prevent background scrolling
 * when modals, dialogs, or drawers are mounted, supporting nested/sequential modals
 * without premature unlocking.
 */
export function useBodyScrollLock(isLocked: boolean = true) {
  useIsomorphicLayoutEffect(() => {
    if (!isLocked) return;

    if (lockCount === 0) {
      origOverflow = document.body.style.overflow;
      origHtmlOverflow = document.documentElement.style.overflow;
      document.body.style.overflow = 'hidden';
      document.documentElement.style.overflow = 'hidden';
    }
    lockCount++;

    return () => {
      lockCount--;
      if (lockCount <= 0) {
        lockCount = 0;
        document.body.style.overflow = origOverflow;
        document.documentElement.style.overflow = origHtmlOverflow;
      }
    };
  }, [isLocked]);
}
