'use client';

import { useState } from 'react';
import type {
  WorkbenchState,
  WorkbenchActions,
  SubAgentRecord,
} from '@/types/workbench.types';
import { useWorkbenchStream } from '@/hooks/useWorkbenchStream';
import { useWorkbenchCart } from '@/hooks/useWorkbenchCart';
import { useWorkbenchQuery, type WorkbenchTurn } from '@/hooks/useWorkbenchQuery';
import { useTelemetry } from '@/hooks/useTelemetry';
import type { OrderDetails } from '@/components/OfficialCheckout';

export function useWorkbench(): WorkbenchState &
  WorkbenchActions & {
    turns: WorkbenchTurn[];
    apiError: { message: string; code: string; details?: string } | null;
    subagents: SubAgentRecord[];
    fetchAuditData: () => Promise<void>;
    settlementOrder: OrderDetails | null;
    setSettlementOrder: (order: OrderDetails | null) => void;
    clearCart: () => void;
  } {
  const { snapshot } = useTelemetry();

  const { subagents, setSubagents } = useWorkbenchStream();

  const {
    turns,
    feedCards,
    auditEntries,
    isLoading,
    currentQuery,
    hasSearched,
    latencyMs,
    modelProfile,
    routingStrategy,
    gatingStatus,
    apiError,
    setApiError,
    executeQuery,
    resetQuery,
    cancelQuery,
    fetchAuditData,
  } = useWorkbenchQuery({
    onSubagentsUpdate: setSubagents,
  });

  const {
    cartItems,
    isCartOpen,
    addToCart,
    updateCartQuantity,
    removeCartItem,
    initiateCheckout,
    cartCheckout,
    toggleCart,
    settlementOrder,
    setSettlementOrder,
    clearCart,
  } = useWorkbenchCart({
    fetchAuditData,
    setApiError,
  });

  return {
    turns,
    feedCards,
    cartItems,
    auditEntries,
    telemetry: snapshot,
    isLoading,
    isCartOpen,
    currentQuery,
    hasSearched,
    latencyMs,
    modelProfile,
    routingStrategy,
    gatingStatus,
    subagents,
    apiError,
    executeQuery,
    addToCart,
    updateCartQuantity,
    removeCartItem,
    initiateCheckout,
    cartCheckout,
    resetQuery,
    cancelQuery,
    toggleCart,
    fetchAuditData,
    settlementOrder,
    setSettlementOrder,
    clearCart,
  };
}
