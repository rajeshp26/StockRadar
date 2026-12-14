'use client';

import { useEffect, useMemo, useState } from 'react';
import { Info } from 'lucide-react';
import { cn } from '@/lib/utils';
import {
    useDividendSummary,
    useDividendUpcoming,
    useDividendHoldings,
    useAllDividends,
    usePortfolioAccounts,
} from '../hooks/usePortfolio';
import { useDividendCurrency } from '../hooks/useDividendCurrency';
import { DividendsSummarySection } from './DividendsSummarySection';
import { DividendsUpcomingCard } from './DividendsUpcomingCard';
import { DividendsHoldingsSection } from './DividendsHoldingsSection';
import { DividendTrendChart } from './DividendTrendChart';
import { DividendSectorChart } from './DividendSectorChart';
import type { MonthlyDividendSummary } from '../types/portfolio.types';

interface DividendsTabProps {
    accountIds?: number[];
}

const SECTIONS = [
    { id: 'dividend-summary', label: 'Summary' },
    { id: 'dividend-trend', label: 'Trend' },
    { id: 'dividend-sector', label: 'Sector' },
    { id: 'dividend-upcoming', label: 'Upcoming' },
    { id: 'dividend-holdings', label: 'Holdings' },
] as const;

export function DividendsTab({ accountIds }: DividendsTabProps) {
    const { data: summary, isLoading: summaryLoading, error: summaryError } = useDividendSummary(accountIds);
    const { data: upcoming, isLoading: upcomingLoading, error: upcomingError } = useDividendUpcoming(accountIds);
    const { data: holdings, isLoading: holdingsLoading, error: holdingsError } = useDividendHoldings(accountIds);
    const { data: allDivs } = useAllDividends(accountIds);
    const { data: accounts } = usePortfolioAccounts();
    const { currency, mixed, format, compact } = useDividendCurrency(summary);
    const [activeSection, setActiveSection] = useState<string>(SECTIONS[0].id);

    const accountNameById = useMemo(
        () => new Map((accounts ?? []).map((account) => [account.account_id, account.account_name])),
        [accounts],
    );
    const accountTypeById = useMemo(
        () => new Map((accounts ?? []).map((account) => [account.account_id, account.account_type])),
        [accounts],
    );

    // Scroll spy for the section navigation; the sticky header offsets the top.
    useEffect(() => {
        const observer = new IntersectionObserver(
            (entries) => {
                const visible = entries
                    .filter((entry) => entry.isIntersecting)
                    .sort((a, b) => a.boundingClientRect.top - b.boundingClientRect.top)[0];
                if (visible?.target?.id) setActiveSection(visible.target.id);
            },
            { rootMargin: '-96px 0px -55% 0px', threshold: 0 },
        );
        for (const section of SECTIONS) {
            const el = document.getElementById(section.id);
            if (el) observer.observe(el);
        }
        return () => observer.disconnect();
    }, []);

    const sectorData = useMemo(() => {
        if (!holdings) return [];
        const map = new Map<string, { value: number; count: number }>();
        let total = 0;
        for (const h of holdings) {
            const sector = h.sector || 'Other';
            const income = h.forward_income;
            const current = map.get(sector) ?? { value: 0, count: 0 };
            current.value += income;
            if (income > 0) current.count += 1;
            map.set(sector, current);
            total += income;
        }
        if (total === 0) return [];
        return Array.from(map.entries())
            .map(([sector, { value, count }]) => ({
                sector,
                value: Math.round(value * 100) / 100,
                count,
            }))
            .filter((row) => row.value > 0)
            .sort((a, b) => b.value - a.value);
    }, [holdings]);

    const monthlyData: MonthlyDividendSummary[] = useMemo(() => {
        if (!allDivs?.monthly_summaries) return [];
        return allDivs.monthly_summaries;
    }, [allDivs]);

    return (
        <div className="space-y-6 animate-fade-up">
            {/* Page Header */}
            <div className="flex justify-between items-start gap-5 flex-wrap">
                <div>
                    <h2 className="text-xl font-bold text-white">Dividend Dashboard</h2>
                    <p className="text-sm text-white/60 mt-1">
                        Portfolio-level dividend income, upcoming payments, and holdings analysis.
                    </p>
                </div>
                <nav aria-label="Dividend sections" className="flex flex-wrap gap-2">
                    {SECTIONS.map((section) => (
                        <a
                            key={section.id}
                            href={`#${section.id}`}
                            aria-current={activeSection === section.id ? 'location' : undefined}
                            className={cn(
                                'glass-chip inline-flex min-h-[44px] cursor-pointer items-center px-3.5 py-2 text-xs text-white/70 transition-colors hover:text-white focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-indigo-400/60 sm:min-h-0',
                                activeSection === section.id &&
                                    'border-indigo-400/40 bg-indigo-500/10 text-white',
                            )}
                        >
                            {section.label}
                        </a>
                    ))}
                </nav>
            </div>

            {summary?.currencies_mixed && (
                <div className="flex items-start gap-2 rounded-xl border border-amber-500/25 bg-amber-500/[0.07] px-4 py-3 text-xs text-amber-100/80">
                    <Info className="mt-0.5 h-3.5 w-3.5 shrink-0 text-amber-300" aria-hidden="true" />
                    <p>
                        <span className="font-bold text-amber-200">Mixed currencies.</span> Dividends
                        span CAD and USD accounts and are summed without FX conversion. Treat the
                        totals as indicative.
                    </p>
                </div>
            )}

            <section id="dividend-summary" className="scroll-mt-24">
                <DividendsSummarySection
                    data={summary}
                    isLoading={summaryLoading}
                    error={summaryError}
                    format={format}
                    mixed={mixed}
                    currencyLabel={currency}
                    updatedAt={summary?.last_updated}
                />
            </section>

            <div id="dividend-trend" className="scroll-mt-24">
                <DividendTrendChart
                    data={monthlyData}
                    resolution="monthly"
                    currency={currency}
                    mixed={mixed}
                    format={format}
                    compact={compact}
                />
            </div>

            <section id="dividend-sector" className="scroll-mt-24">
                <DividendSectorChart data={sectorData} currency={currency} mixed={mixed} />
            </section>

            <section id="dividend-upcoming" className="scroll-mt-24">
                <DividendsUpcomingCard
                    data={upcoming}
                    isLoading={upcomingLoading}
                    error={upcomingError}
                    format={format}
                    mixed={mixed}
                />
            </section>

            <section id="dividend-holdings" className="scroll-mt-24">
                <DividendsHoldingsSection
                    data={holdings}
                    isLoading={holdingsLoading}
                    error={holdingsError}
                    accountIds={accountIds}
                    format={format}
                    accountNameById={accountNameById}
                    accountTypeById={accountTypeById}
                />
            </section>
        </div>
    );
}
