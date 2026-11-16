'use client';

import React, { forwardRef } from 'react';
import { Loader2 } from 'lucide-react';

export interface ButtonProps extends React.ButtonHTMLAttributes<HTMLButtonElement> {
  variant?: 'primary' | 'secondary' | 'outline' | 'ghost' | 'danger';
  size?: 'sm' | 'md' | 'lg' | 'icon';
  isLoading?: boolean;
  leftIcon?: React.ReactNode;
  rightIcon?: React.ReactNode;
}

const variantStyles: Record<NonNullable<ButtonProps['variant']>, string> = {
  primary: 'bg-[#0052FF] hover:bg-[#0043D1] active:bg-[#0035A8] text-white border-transparent font-semibold',
  secondary: 'bg-[#1E1E1E] hover:bg-[#262626] active:bg-[#141414] text-[#FAFAFA] border border-[#27272A] hover:border-[#3F3F46] font-medium',
  outline: 'bg-transparent hover:bg-[#1E1E1E] active:bg-[#141414] text-[#FAFAFA] border border-[#27272A] hover:border-[#3F3F46] font-medium',
  ghost: 'bg-transparent hover:bg-[#1E1E1E] active:bg-[#141414] text-[#FAFAFA] border-transparent font-medium',
  danger: 'bg-[#DC2626] hover:bg-[#B91C1C] active:bg-[#991B1B] text-white border-transparent font-semibold',
};

const sizeStyles: Record<NonNullable<ButtonProps['size']>, string> = {
  sm: 'h-8 px-2.5 text-[11px] rounded-md gap-1.5',
  md: 'h-9 px-3.5 text-xs rounded-md gap-2',
  lg: 'h-10 px-4 text-sm rounded-md gap-2',
  icon: 'h-9 w-9 p-0 rounded-md justify-center shrink-0',
};

export const Button = forwardRef<HTMLButtonElement, ButtonProps>(
  (
    {
      variant = 'secondary',
      size = 'md',
      isLoading = false,
      leftIcon,
      rightIcon,
      className = '',
      children,
      disabled,
      ...props
    },
    ref
  ) => {
    const isActuallyDisabled = disabled || isLoading;

    return (
      <button
        ref={ref}
        disabled={isActuallyDisabled}
        className={`inline-flex items-center justify-center font-sans transition-colors cursor-pointer select-none focus:outline-none focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#0052FF] disabled:opacity-50 disabled:cursor-not-allowed whitespace-nowrap ${variantStyles[variant]} ${sizeStyles[size]} ${className}`}
        {...props}
      >
        {isLoading ? (
          <Loader2 className="w-4 h-4 animate-spin shrink-0" />
        ) : (
          leftIcon && <span className="shrink-0">{leftIcon}</span>
        )}
        {children && <span>{children}</span>}
        {!isLoading && rightIcon && <span className="shrink-0">{rightIcon}</span>}
      </button>
    );
  }
);

Button.displayName = 'Button';
