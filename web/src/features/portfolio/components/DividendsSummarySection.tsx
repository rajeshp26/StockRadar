'use client';

import { AccentLine, SectionHeader } from './DividendsSharedUI';
import { MetricCard } from './MetricCard';
import { GoalProgressCard } from './GoalProgressCard';
import type { PortfolioDividendSummary } from '../types/portfolio.types';
import { useCurrencyFormatter } from '../hooks/use-currency-formatter';

interface DividendsSummarySectionProps {
    data: PortfolioDividendSummary | undefined;
    isLoading: boolean;
    error: Error | null;
    format?: (value: number | null | undefined) => string;
    mixed?: boolean;
    currencyLabel?: string;
    updatedAt?: string | null;
}

function updatedLabel(value?: string | null): string | null {
    if (!value) return null;
    const date = new Date(value);
    if (Number.isNaN(date.getTime())) return null;
    return date.toLocaleString(undefined, {
        month: 'short',
        day: 'numeric',
        hour: 'numeric',
        minute: '2-digit',
    });
}

export function DividendsSummarySection({
    data,
    isLoading,
    error,
    format,
    mixed,
    currencyLabel,
    updatedAt,
}: DividendsSummarySectionProps) {
    const fallbackFormat = useCurrencyFormatter();
    const amount = format ?? fallbackFormat;
    const isMixed = mixed ?? data?.currencies_mixed ?? false;
    const label =
        currencyLabel ??
        (data?.currency && data.currency !== 'Mixed' ? data.currency : 'USD');

    if (error) {
        return (
            <div className="panel-solid p-8 relative overflow-hidden text-center">
                <AccentLine />
                <p className="text-sm text-financial-down">Failed to load dividend summary</p>
            </div>
        );
    }

    if (isLoading || !data) {
        return (
            <div className="panel-solid p-5 sm:p-8 relative overflow-hidden">
                <AccentLine />
                <SectionHeader title="Dividend Summary" subtitle="Portfolio-level income metrics" />
                <div className="grid grid-cols-2 md:grid-cols-3 lg:grid-cols-6 gap-4">
                    {Array.from({ length: 6 }).map((_, i) => (
                        <div key={i} className="h-24 rounded-2xl bg-white/5 glass-shimmer" />
                    ))}
                </div>
            </div>
        );
    }

    const safetyValue = data.portfolio_safety.value;
    const safetyCoverage = data.portfolio_safety.coverage_pct;
    const safetyLabel =
        safetyValue == null ? '' : safetyValue >= 70 ? 'safe' : safetyValue >= 40 ? 'fair' : 'risky';
    const updated = updatedLabel(updatedAt ?? data.last_updated);

    return (
        <div className="panel-solid p-5 sm:p-8 relative overflow-hidden">
            <AccentLine />
            <SectionHeader
                title="Dividend Summary"
                subtitle={`Portfolio-level income metrics${updated ? ` · Updated ${updated}` : ''}`}
                action={
                    <span className="hidden rounded-full border border-white/10 bg-white/[0.05] px-2.5 py-1 text-[10px] font-bold uppercase tracking-wider text-white/70 sm:inline-flex">
                        {isMixed ? 'Mixed currencies' : label}
                    </span>
                }
            />
            <div className="space-y-6">
                <div className="grid grid-cols-2 md:grid-cols-3 lg:grid-cols-6 gap-4">
                    <MetricCard
                        label="Trailing 12M"
                        value={amount(data.trailing_12m_income)}
                        subtitle="actual dividends received"
                    />
                    <MetricCard
                        label="Forward Est. Annual"
                        value={amount(data.forward_annual_estimate)}
                        subtitle="shares × latest DPS × 4"
                    />
                    <MetricCard
                        label="YTD Dividends"
                        value={amount(data.ytd_dividends)}
                        subtitle="calendar year to date"
                    />
                    <MetricCard
                        label="Forward Yield on Cost"
                        value={data.forward_yield_on_cost != null ? `${data.forward_yield_on_cost.toFixed(2)}%` : '—'}
                        subtitle="dividend payers only"
                    />
                    <MetricCard
                        label="Avg Monthly (Trailing)"
                        value={amount(data.avg_monthly_trailing)}
                        subtitle="trailing 12M / 12"
                    />
                    <MetricCard
                        label="Avg Monthly (Forward)"
                        value={amount(data.avg_monthly_forward)}
                        subtitle="forward estimate / 12"
                    />
                </div>
                <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
                    <MetricCard
                        label="Portfolio Growth 5Y"
                        value={data.portfolio_growth_5yr.value != null ? `${data.portfolio_growth_5yr.value.toFixed(2)}%` : '—'}
                        subtitle="weighted avg by forward income"
                        coveragePct={data.portfolio_growth_5yr.coverage_pct}
                    />
                    <MetricCard
                        label="Portfolio Safety"
                        value={safetyValue != null ? safetyValue.toFixed(1) : '—'}
                        subtitle={`${safetyLabel}${safetyCoverage < 50 ? ' · covered income only' : ''}`}
                        coveragePct={safetyCoverage}
                    />
                    <GoalProgressCard
                        monthlyIncome={data.goal_progress?.monthly_income ?? data.avg_monthly_forward}
                        monthlyGoal={data.goal_progress?.monthly_goal ?? null}
                        format={amount}
                    />
                </div>
            </div>
        </div>
    );
}
