'use client';

import { useState, useMemo, useEffect } from 'react';
import Link from 'next/link';
import { cn } from '@/lib/utils';
import { Input } from '@/components/ui/input';
import { Button } from '@/components/ui/button';
import { AccentLine, SectionHeader } from './DividendsSharedUI';
import { useCurrencyFormatter } from '../hooks/use-currency-formatter';
import type { UpcomingExDate } from '../types/portfolio.types';

interface DividendsUpcomingCardProps {
    data: UpcomingExDate[] | undefined;
    isLoading: boolean;
    error: Error | null;
    format?: (value: number | null | undefined) => string;
    mixed?: boolean;
}

const DOW = ['Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat'];

function fmtKey(d: Date): string {
    const y = d.getFullYear();
    const m = String(d.getMonth() + 1).padStart(2, '0');
    const dd = String(d.getDate()).padStart(2, '0');
    return `${y}-${m}-${dd}`;
}

function fmtLabel(dateStr: string): string {
    const d = new Date(dateStr + 'T00:00:00');
    return d.toLocaleDateString(undefined, {
        weekday: 'long',
        month: 'long',
        day: 'numeric',
        year: 'numeric',
    });
}

function daysUntil(dateStr: string): number {
    const today = new Date();
    today.setHours(0, 0, 0, 0);
    const d = new Date(dateStr + 'T00:00:00');
    return Math.ceil((d.getTime() - today.getTime()) / (1000 * 60 * 60 * 24));
}

export function DividendsUpcomingCard({ data, isLoading, error, format, mixed }: DividendsUpcomingCardProps) {
    const fallbackFormat = useCurrencyFormatter();
    const amount = format ?? fallbackFormat;
    const isMixed = mixed ?? false;
    const todayKey = useMemo(() => fmtKey(new Date()), []);

    const [viewMonth, setViewMonth] = useState(() => {
        const d = new Date();
        return new Date(d.getFullYear(), d.getMonth(), 1);
    });
    const [selectedKey, setSelectedKey] = useState<string | null>(null);
    const [search, setSearch] = useState('');

    const byDate = useMemo(() => {
        const map = new Map<string, UpcomingExDate[]>();
        if (!data) return map;
        for (const item of data) {
            if (!map.has(item.ex_dividend_date)) map.set(item.ex_dividend_date, []);
            map.get(item.ex_dividend_date)!.push(item);
        }
        return map;
    }, [data]);

    const q = search.trim().toUpperCase();

    const filteredByDate = useMemo(() => {
        if (!q) return byDate;
        const map = new Map<string, UpcomingExDate[]>();
        for (const [date, items] of byDate) {
            const matching = items.filter((i) => i.symbol.toUpperCase().includes(q));
            if (matching.length) map.set(date, matching);
        }
        return map;
    }, [byDate, q]);

    useEffect(() => {
        if (!data || selectedKey) return;
        const keys = Array.from(byDate.keys()).sort();
        const next = keys.find((k) => k >= todayKey);
        if (next) setSelectedKey(next);
    }, [data, byDate, todayKey, selectedKey]);

    const calendarDays = useMemo(() => {
        const y = viewMonth.getFullYear();
        const m = viewMonth.getMonth();
        const first = new Date(y, m, 1);
        const start = new Date(first);
        start.setDate(first.getDate() - first.getDay());
        const days: Date[] = [];
        for (let i = 0; i < 42; i++) {
            const d = new Date(start);
            d.setDate(start.getDate() + i);
            days.push(d);
        }
        return days;
    }, [viewMonth]);

    const selectedItems = selectedKey ? filteredByDate.get(selectedKey) ?? [] : [];

    if (error) {
        return (
            <div className="panel-solid p-8 relative overflow-hidden">
                <AccentLine />
                <SectionHeader title="Ex-Dates Calendar" subtitle="Expected dividend payments" />
                <p className="text-sm text-financial-down">Failed to load upcoming ex-dates</p>
            </div>
        );
    }

    if (isLoading) {
        return (
            <div className="panel-solid p-8 relative overflow-hidden">
                <AccentLine />
                <SectionHeader title="Ex-Dates Calendar" subtitle="Expected dividend payments" />
                <div className="h-[400px] rounded-xl bg-white/5 glass-shimmer" />
            </div>
        );
    }

    if (!data || data.length === 0) {
        return (
            <div className="panel-solid p-8 relative overflow-hidden">
                <AccentLine />
                <SectionHeader title="Ex-Dates Calendar" subtitle="Expected dividend payments" />
                <p className="text-sm italic text-white/60">No upcoming ex-dates found</p>
            </div>
        );
    }

    return (
        <div className="panel-solid p-3 sm:p-6 lg:p-8 relative overflow-hidden">
            <AccentLine />
            <SectionHeader
                title="Ex-Dates Calendar"
                subtitle={`Pick a day to see which tickers go ex. Amounts are predicted${isMixed ? ' · mixed currencies' : ''}.`}
            />

            <div className="flex flex-wrap items-center gap-3 mb-5">
                <Input
                    type="text"
                    aria-label="Filter ex-dates by ticker"
                    placeholder="Filter by ticker..."
                    value={search}
                    onChange={(e) => setSearch(e.target.value)}
                    className="glass-input min-w-[180px] flex-1 text-sm"
                />
            </div>

            <div className="grid grid-cols-1 lg:grid-cols-[1.1fr_0.9fr] gap-5">
                <div>
                    <div className="flex items-center justify-between gap-3 mb-3">
                        <Button
                            type="button"
                            variant="ghost"
                            className="glass-btn h-11 w-11 p-0 text-sm"
                            onClick={() => setViewMonth(new Date(viewMonth.getFullYear(), viewMonth.getMonth() - 1, 1))}
                            aria-label="Previous month"
                        >
                            ←
                        </Button>
                        <span className="font-bold text-base capitalize">
                            {viewMonth.toLocaleDateString(undefined, { month: 'long', year: 'numeric' })}
                        </span>
                        <Button
                            type="button"
                            variant="ghost"
                            className="glass-btn h-11 w-11 p-0 text-sm"
                            onClick={() => setViewMonth(new Date(viewMonth.getFullYear(), viewMonth.getMonth() + 1, 1))}
                            aria-label="Next month"
                        >
                            →
                        </Button>
                    </div>

                    <div className="grid grid-cols-7 gap-0.5 mb-1 sm:gap-1">
                        {DOW.map((d) => (
                            <div
                                key={d}
                                className="py-2 text-center text-[11px] font-semibold uppercase tracking-widest text-white/50"
                            >
                                {d}
                            </div>
                        ))}
                    </div>

                    <div className="grid grid-cols-7 gap-0.5 sm:gap-1">
                        {calendarDays.map((d, i) => {
                            const key = fmtKey(d);
                            const inMonth = d.getMonth() === viewMonth.getMonth();
                            const isToday = key === todayKey;
                            const isSelected = key === selectedKey;
                            const items = filteredByDate.get(key);
                            const count = items?.length ?? 0;
                            const soon = count > 0 && daysUntil(key) >= 0 && daysUntil(key) <= 3;

                            return (
                                <Button
                                    key={i}
                                    type="button"
                                    variant="ghost"
                                    disabled={!inMonth}
                                    aria-pressed={isSelected}
                                    aria-current={isToday ? 'date' : undefined}
                                    aria-label={`${fmtLabel(key)}${count > 0 ? `, ${count} ex-date${count === 1 ? '' : 's'}` : ''}${isSelected ? ', selected' : ''}`}
                                    onClick={() => setSelectedKey(key)}
                                    className={cn(
                                        'relative aspect-square h-auto min-h-[44px] w-full rounded-xl border border-transparent p-0 text-sm font-semibold transition-all duration-150 disabled:opacity-100',
                                        inMonth ? 'text-white' : 'text-white/20',
                                        isToday && 'ring-2 ring-indigo-500 ring-offset-2 ring-offset-transparent',
                                        isSelected && 'bg-indigo-500/20 border-indigo-500/40',
                                        count > 0 && !isSelected
                                            && 'border-amber-500/30 bg-gradient-to-b from-amber-500/10 to-amber-500/[0.03]',
                                        inMonth && 'hover:border-indigo-500/50 hover:bg-indigo-500/[0.08]',
                                    )}
                                >
                                    {d.getDate()}
                                    {count > 0 && (
                                        <span
                                            className={cn(
                                                'absolute -right-0.5 -top-0.5 flex h-[18px] min-w-[18px] items-center justify-center rounded-full px-1 text-[10px] font-extrabold leading-none',
                                                soon ? 'bg-rose-500 text-gray-900' : 'bg-amber-400 text-gray-900',
                                            )}
                                        >
                                            {count}
                                        </span>
                                    )}
                                </Button>
                            );
                        })}
                    </div>

                    <div className="mt-4 flex flex-wrap items-center gap-4 text-xs text-white/60">
                        <span className="inline-flex items-center gap-1.5">
                            <span className="inline-block h-2.5 w-2.5 rounded-full ring-2 ring-indigo-500" />
                            Today
                        </span>
                        <span className="inline-flex items-center gap-1.5">
                            <span className="inline-block h-2.5 w-2.5 rounded-sm bg-indigo-500/40" />
                            Selected
                        </span>
                        <span className="inline-flex items-center gap-1.5">
                            <span className="inline-block h-2.5 w-2.5 rounded-full bg-amber-400" />
                            Has ex-date
                        </span>
                        <span className="inline-flex items-center gap-1.5">
                            <span className="inline-block h-2.5 w-2.5 rounded-full bg-rose-500" />
                            ≤3 days away
                        </span>
                    </div>
                </div>

                <div>
                    <h3 className="mb-3 text-base font-bold">
                        {selectedKey ? fmtLabel(selectedKey) : 'Select a day'}
                    </h3>
                    {selectedItems.length === 0 ? (
                        <p className="text-sm text-white/60">
                            {selectedKey
                                ? `No ex-dates on this day${q ? ' for that ticker' : ''}.`
                                : 'Click any day with a dot to see the tickers going ex.'}
                        </p>
                    ) : (
                        <ul className="space-y-3">
                            {selectedItems
                                .slice()
                                .sort((a, b) => a.symbol.localeCompare(b.symbol))
                                .map((item) => (
                                    <li
                                        key={item.symbol}
                                        className="rounded-xl border border-white/[0.06] bg-white/[0.03] p-3.5"
                                    >
                                        <div className="mb-2 flex items-center justify-between gap-3">
                                            <Link
                                                href={`/analysis/${item.symbol}`}
                                                className="font-mono text-sm font-bold text-white hover:text-indigo-300"
                                            >
                                                {item.symbol}
                                            </Link>
                                            <span
                                                className={cn(
                                                    'rounded-full border px-2 py-0.5 text-[10px] font-bold uppercase tracking-wider',
                                                    item.confidence === 'high'
                                                        ? 'border-emerald-500/25 bg-emerald-500/10 text-emerald-300'
                                                        : item.confidence === 'medium'
                                                          ? 'border-amber-500/25 bg-amber-500/10 text-amber-300'
                                                          : 'border-rose-500/25 bg-rose-500/10 text-rose-300',
                                                )}
                                            >
                                                {item.trust_label ?? item.confidence}
                                            </span>
                                        </div>
                                        <div className="space-y-1 text-sm">
                                            <div className="flex justify-between gap-4">
                                                <span className="text-white/60">Dividend / share</span>
                                                <span className="font-semibold tabular-nums">
                                                    {amount(item.amount_per_share)}
                                                </span>
                                            </div>
                                            <div className="flex justify-between gap-4 border-t border-dashed border-white/[0.06] pt-1">
                                                <span className="text-white/60">Est. income</span>
                                                <span className="font-semibold tabular-nums">
                                                    {amount(item.estimated_income)}
                                                </span>
                                            </div>
                                        </div>
                                    </li>
                                ))}
                        </ul>
                    )}
                </div>
            </div>
        </div>
    );
}
