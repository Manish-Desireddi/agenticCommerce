'use client';

import React, { useState, useEffect } from "react";
import dynamic from 'next/dynamic';

const OnboardingFlow = dynamic(
  () => import("@/components/onboarding/OnboardingFlow").then((mod) => mod.OnboardingFlow),
  { ssr: false }
);

export default function OnboardingPage() {
  const [isMounted, setIsMounted] = useState(false);

  useEffect(() => {
    setIsMounted(true);
  }, []);

  if (!isMounted) {
    return (
      <div className="min-h-screen bg-[#0A0A0A] flex items-center justify-center font-sans">
        <div className="skeleton-shimmer h-12 w-64 rounded-[8px]" />
      </div>
    );
  }

  return <OnboardingFlow />;
}
