'use client';

import React from 'react';
import { AgenticCommerceLogo } from '@/components/AgenticCommerceLogo';

export const ElementalBackground: React.FC = () => {
  return (
    <div 
      className="pointer-events-none fixed inset-0 -z-10 w-full h-full select-none overflow-hidden" 
      aria-hidden="true"
    >
      {/* ── Layer 1: Zero-CPU Radial Gradient Mesh ── */}
      <div 
        className="absolute inset-0" 
        style={{
          background: `
            radial-gradient(circle at 50% 10%, rgba(0, 82, 255, 0.12) 0%, transparent 60%),
            radial-gradient(circle at 85% 60%, rgba(0, 53, 168, 0.25) 0%, transparent 50%),
            radial-gradient(circle at 15% 75%, rgba(0, 82, 255, 0.08) 0%, transparent 45%),
            var(--blade-canvas-bg)
          `
        }}
      />

      {/* ── Layer 2: Subtle Ambient Tech Dot Grid ── */}
      <div 
        className="absolute inset-0 opacity-[0.14]"
        style={{
          backgroundImage: 'radial-gradient(rgba(255, 255, 255, 0.25) 1px, transparent 1px)',
          backgroundSize: '32px 32px'
        }}
      />

      {/* ── Layer 3: Static Watermark Silhouette (Bespoke Agentic Commerce Emblem) ── */}
      <div className="absolute inset-0 flex items-center justify-center opacity-[0.04] transform scale-125">
        <AgenticCommerceLogo className="w-[500px] h-[500px] max-w-full" />
      </div>

      {/* ── Layer 4: Vignette Edge Fade ── */}
      <div 
        className="absolute inset-0" 
        style={{
          background: 'radial-gradient(ellipse at center, transparent 40%, var(--blade-canvas-bg) 95%)'
        }}
      />
    </div>
  );
};
