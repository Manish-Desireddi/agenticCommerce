'use client';

import React from 'react';

interface MagneticButtonProps {
  children: React.ReactNode;
  onClick?: () => void;
  disabled?: boolean;
  variant?: 'primary' | 'secondary' | 'ghost';
  size?: 'sm' | 'md' | 'lg';
  icon?: React.ReactNode;
  className?: string;
  type?: 'button' | 'submit';
}

const SIZE_CLASSES = {
  sm: 'text-xs px-3 py-1.5',
  md: 'text-sm px-4 py-2',
  lg: 'text-base px-6 py-3',
} as const;

const VARIANT_CLASSES = {
  primary: 'bg-[#0052FF] text-white hover:bg-[#0043D1] active:bg-[#0035A8]',
  secondary: 'bg-[#141414] text-[#FAFAFA] border border-[#27272A] hover:bg-[#1E1E1E] hover:border-[#3F3F46]',
  ghost: 'bg-transparent text-[#71717A] hover:text-[#FAFAFA] hover:bg-[#1E1E1E]',
} as const;

export const MagneticButton: React.FC<MagneticButtonProps> = ({
  children,
  onClick,
  disabled = false,
  variant = 'primary',
  size = 'md',
  icon,
  className = '',
  type = 'button',
}) => {
  return (
    <button
      type={type}
      onClick={onClick}
      disabled={disabled}
      className={[
        'magnetic-btn inline-flex items-center gap-2 font-semibold rounded-blade transition-all',
        'focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blade-primary-accent focus-visible:ring-offset-2',
        'disabled:opacity-50 disabled:pointer-events-none',
        SIZE_CLASSES[size],
        VARIANT_CLASSES[variant],
        className,
      ].join(' ')}
    >
      <span>{children}</span>
      {icon && (
        <span className="inline-flex items-center justify-center w-4 h-4 shrink-0">
          {icon}
        </span>
      )}
    </button>
  );
};

