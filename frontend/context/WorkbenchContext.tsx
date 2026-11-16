'use client';

import React, { createContext, useContext } from 'react';
import { useWorkbench } from '@/hooks/useWorkbench';

const WorkbenchContext = createContext<ReturnType<typeof useWorkbench> | undefined>(undefined);

export const WorkbenchProvider: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  const workbenchState = useWorkbench();
  return (
    <WorkbenchContext.Provider value={workbenchState}>
      {children}
    </WorkbenchContext.Provider>
  );
};

export const useWorkbenchContext = () => {
  const context = useContext(WorkbenchContext);
  if (!context) {
    throw new Error('useWorkbenchContext must be used within a WorkbenchProvider');
  }
  return context;
};
