import React from "react";
import { LucideIcon } from "lucide-react";

interface PageBannerProps {
  title: string;
  description: string;
  badgeText: string;
  BadgeIcon: LucideIcon;
  statsLabel?: string;
  statsValue?: string;
  statsStatusColor?: string;
  children?: React.ReactNode;
}

export const PageBanner: React.FC<PageBannerProps> = ({
  title,
  description,
  badgeText,
  BadgeIcon,
  statsLabel,
  statsValue,
  statsStatusColor = "bg-[#059669]",
  children
}) => {
  return (
    <div className="blade-card p-4 sm:p-6 bg-blade-surface text-blade-high-contrast flex flex-col md:flex-row items-start md:items-center justify-between gap-4 border-b border-blade-border rounded-lg">
      <div className="space-y-1.5 min-w-0 flex-1">
        <div className="flex items-center gap-2">
          <span className="text-[10px] font-mono font-bold uppercase tracking-wider px-2 py-0.5 rounded bg-[#1E1E1E] text-[#0052FF] border border-[#27272A] flex items-center gap-1.5">
            <BadgeIcon className="w-3 h-3" />
            {badgeText}
          </span>
        </div>
        <h1 className="text-lg sm:text-2xl font-bold font-sans text-blade-high-contrast leading-snug tracking-normal break-words">
          {title}
        </h1>
        <p className="text-xs text-blade-muted max-w-2xl break-words">
          {description}
        </p>
      </div>

      <div className="flex flex-wrap items-center gap-3 w-full md:w-auto">
        {children}
        {statsLabel && statsValue && (
          <div className="flex items-center gap-2 px-3 py-2 rounded-md bg-blade-interactive-surface border border-blade-border text-xs font-mono">
            <span className={`w-2 h-2 rounded-full ${statsStatusColor} animate-pulse`} />
            <span className="text-blade-muted">{statsLabel}</span>
            <span className="font-bold text-blade-high-contrast tabular-nums">{statsValue}</span>
          </div>
        )}
      </div>
    </div>
  );
};
