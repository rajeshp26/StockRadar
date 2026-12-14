'use client';

import { Progress } from '@/components/ui/progress';
import { useCurrencyFormatter } from '../hooks/use-currency-formatter';

interface GoalProgressCardProps {
    monthlyIncome: number;
    monthlyGoal: number | null;
    format?: (value: number | null | undefined) => string;
}

export function GoalProgressCard({ monthlyIncome, monthlyGoal, format }: GoalProgressCardProps) {
    const fallbackFormat = useCurrencyFormatter();
    const amount = format ?? fallbackFormat;
    const pct = monthlyGoal && monthlyGoal > 0 ? Math.min(100, (monthlyIncome / monthlyGoal) * 100) : 0;

    return (
        <div className="glass-stat">
            <p className="glass-overline">Goal Progress</p>
            {monthlyGoal ? (
                <>
                    <div className="flex flex-wrap items-baseline justify-between gap-1 text-sm mb-1.5">
                        <span className="text-lg font-black text-white tabular-nums">{amount(monthlyIncome)}</span>
                        <span className="text-white/50 tabular-nums">/ {amount(monthlyGoal)}</span>
                    </div>
                    <Progress value={pct} className="mt-2 h-1.5 bg-white/10" />
                    <p className="text-[10px] text-white/60 mt-1.5">{pct.toFixed(1)}% of monthly goal</p>
                </>
            ) : (
                <>
                    <p className="text-xl font-black tracking-tight text-white tabular-nums sm:text-2xl">{amount(monthlyIncome)}</p>
                    <p className="text-[10px] text-white/60 mt-1">
                        No monthly income goal set.
                    </p>
                </>
            )}
        </div>
    );
}
