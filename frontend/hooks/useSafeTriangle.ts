'use client';

import { useRef, useCallback, useEffect } from 'react';

interface Point {
  x: number;
  y: number;
}

interface UseSafeTriangleOptions {
  submenuRef: React.RefObject<HTMLElement | null>;
  isOpen: boolean;
  onClose: () => void;
  gracePeriodMs?: number;
}

/**
 * 2D Vector Cross Product of (B - A) and (P - A).
 * Sign indicates whether point P lies to the left or right of directed segment AB.
 */
function crossProduct2D(p: Point, a: Point, b: Point): number {
  return (b.x - a.x) * (p.y - a.y) - (b.y - a.y) * (p.x - a.x);
}

/**
 * Tests whether point P lies inside triangle ABC using vector cross products.
 */
function isPointInTriangle(p: Point, a: Point, b: Point, c: Point): boolean {
  const cp1 = crossProduct2D(p, a, b);
  const cp2 = crossProduct2D(p, b, c);
  const cp3 = crossProduct2D(p, c, a);

  const hasNeg = cp1 < 0 || cp2 < 0 || cp3 < 0;
  const hasPos = cp1 > 0 || cp2 > 0 || cp3 > 0;

  return !(hasNeg && hasPos);
}

/**
 * Amazon-style Safe Triangle cursor trajectory hook.
 * Prevents premature dropdown/submenu closures when the user moves diagonally
 * from a navigation trigger toward a floating submenu.
 */
export function useSafeTriangle({
  submenuRef,
  isOpen,
  onClose,
  gracePeriodMs = 180,
}: UseSafeTriangleOptions) {
  const lastPosRef = useRef<Point | null>(null);
  const currentPosRef = useRef<Point | null>(null);
  const closeTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const isInsideSubmenuRef = useRef<boolean>(false);

  const clearCloseTimer = useCallback(() => {
    if (closeTimerRef.current) {
      clearTimeout(closeTimerRef.current);
      closeTimerRef.current = null;
    }
  }, []);

  const scheduleClose = useCallback(() => {
    clearCloseTimer();
    closeTimerRef.current = setTimeout(() => {
      if (!isInsideSubmenuRef.current) {
        onClose();
      }
    }, gracePeriodMs);
  }, [clearCloseTimer, onClose, gracePeriodMs]);

  // Global mousemove tracker for vector calculations
  useEffect(() => {
    if (!isOpen) {
      lastPosRef.current = null;
      currentPosRef.current = null;
      clearCloseTimer();
      return;
    }

    const handleMouseMove = (e: MouseEvent) => {
      lastPosRef.current = currentPosRef.current;
      currentPosRef.current = { x: e.clientX, y: e.clientY };
    };

    window.addEventListener('mousemove', handleMouseMove, { passive: true });
    return () => {
      window.removeEventListener('mousemove', handleMouseMove);
    };
  }, [isOpen, clearCloseTimer]);

  const handleTriggerMouseLeave = useCallback(
    (e: React.MouseEvent) => {
      if (!isOpen || !submenuRef.current) {
        scheduleClose();
        return;
      }

      const rect = submenuRef.current.getBoundingClientRect();
      const currentPos = currentPosRef.current || { x: e.clientX, y: e.clientY };
      const lastPos = lastPosRef.current || currentPos;

      // Submenu bounds: corner points facing the trigger
      // If submenu is below: top-left (B) and top-right (C)
      // If submenu is to the right: top-left (B) and bottom-left (C)
      const isSubmenuBelow = rect.top >= e.clientY;

      let b: Point;
      let c: Point;

      if (isSubmenuBelow) {
        b = { x: rect.left, y: rect.top };
        c = { x: rect.right, y: rect.top };
      } else {
        b = { x: rect.left, y: rect.top };
        c = { x: rect.left, y: rect.bottom };
      }

      // Check if cursor is navigating within triangle towards submenu
      const inTriangle = isPointInTriangle(currentPos, lastPos, b, c);

      if (inTriangle) {
        // Protected diagonal trajectory: provide grace period
        clearCloseTimer();
        closeTimerRef.current = setTimeout(() => {
          if (!isInsideSubmenuRef.current) {
            onClose();
          }
        }, gracePeriodMs);
      } else {
        // Deliberate exit outside safe corridor
        scheduleClose();
      }
    },
    [isOpen, submenuRef, scheduleClose, clearCloseTimer, onClose, gracePeriodMs]
  );

  const handleSubmenuMouseEnter = useCallback(() => {
    isInsideSubmenuRef.current = true;
    clearCloseTimer();
  }, [clearCloseTimer]);

  const handleSubmenuMouseLeave = useCallback(() => {
    isInsideSubmenuRef.current = false;
    scheduleClose();
  }, [scheduleClose]);

  // Cleanup on unmount
  useEffect(() => {
    return () => {
      clearCloseTimer();
    };
  }, [clearCloseTimer]);

  return {
    handleTriggerMouseLeave,
    handleSubmenuMouseEnter,
    handleSubmenuMouseLeave,
    clearCloseTimer,
  };
}
