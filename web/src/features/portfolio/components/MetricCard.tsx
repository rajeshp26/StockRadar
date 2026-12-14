'use client';

import { cn } from '@/lib/utils';

interface MetricCardProps {
    label: string;
    value: string;
    subtitle?: string;
    coveragePct?: number;
    trend?: 'up' | 'down' | 'neutral';
    trendLabel?: string;
    className?: string;
}

export function MetricCard({ label, value, subtitle, coveragePct, trend, trendLabel, className }: MetricCardProps) {
    return (
        <div className={cn('glass-stat p-4 sm:p-5', className)}>
            <p className="glass-overline min-h-[45px] sm:min-h-[30px]">{label}</p>
            <p className="text-lg font-black tracking-tight text-white leading-tight whitespace-nowrap tabular-nums sm:text-2xl">{value}</p>
            {subtitle && (
                <p className="text-[10px] text-white/60 leading-relaxed mt-1">{subtitle}</p>
            )}
            <div className="flex items-center gap-2 mt-2">
                {trend && (
                    <span className={cn(
                        'text-xs font-black',
                        trend === 'up' && 'text-financial-up',
                        trend === 'down' && 'text-financial-down',
                        trend === 'neutral' && 'text-amber-400',
                    )}>
                        {trend === 'up' && '↑ '}{trend === 'down' && '↓ '}{trendLabel || trend}
                    </span>
                )}
                {coveragePct !== undefined && (
                    <span className="text-[10px] text-white/50 font-mono">{coveragePct}% coverage</span>
                )}
            </div>
        </div>
    );
}
