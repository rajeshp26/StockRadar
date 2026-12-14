"use client";
import type { ReactNode } from "react";

export function AccentLine() {
    return (
        <div
            className="pointer-events-none absolute inset-x-0 top-0 z-10 h-px bg-[linear-gradient(90deg,transparent,rgba(99,102,241,0.5)_40%,rgba(139,92,246,0.3)_70%,transparent)]"
            aria-hidden="true"
        />
    );
}

export function SectionHeader({
    title,
    subtitle,
    action,
}: {
    title: string;
    subtitle?: string;
    action?: ReactNode;
}) {
    return (
        <div className="mb-6 flex flex-wrap items-start justify-between gap-4">
            <div>
                <h3 className="text-lg font-black text-white tracking-tight">{title}</h3>
                {subtitle && (
                    <p className="text-xs text-white/60 mt-1">{subtitle}</p>
                )}
            </div>
            {action}
        </div>
    );
}
