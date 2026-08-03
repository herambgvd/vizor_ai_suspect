"use client";

import { Icon } from "@iconify/react";

// Generic placeholder for pages that are planned but not built yet.
export default function ComingSoon({
  title = "Coming soon",
  subtitle = "This feature is on the way.",
  icon = "heroicons-outline:sparkles",
}) {
  return (
    <div className="flex flex-1 min-h-[70vh] items-center justify-center p-6">
      <div className="flex flex-col items-center text-center max-w-md">
        <div className="h-16 w-16 rounded-2xl border border-card-border bg-card flex items-center justify-center mb-5">
          <Icon icon={icon} className="text-3xl text-blue-400" />
        </div>
        <h1 className="text-xl font-semibold text-foreground">{title}</h1>
        <span className="mt-2 inline-flex items-center gap-1.5 rounded-full border border-card-border bg-hover px-3 py-1 text-[11px] font-semibold uppercase tracking-widest text-muted">
          <Icon icon="heroicons-outline:clock" className="text-xs" />
          Coming soon
        </span>
        <p className="mt-4 text-sm text-muted leading-relaxed">{subtitle}</p>
      </div>
    </div>
  );
}
