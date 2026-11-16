'use client';

import React from 'react';
import { Suspense } from 'react';
import { ResolutionClient } from './ResolutionClient';

export default function ResolutionPage() {
  return (
    <Suspense
      fallback={
        <div className="min-h-screen bg-[#0A0A0A] flex items-center justify-center font-mono text-xs text-[#71717A]">
          Loading Resolution Desk...
        </div>
      }
    >
      <div className="min-h-screen bg-[#0A0A0A] flex flex-col">
        <ResolutionClient />
      </div>
    </Suspense>
  );
}
