'use client';

import { useEffect, useMemo, useState } from 'react';
import { BarChart, Bar, Cell, XAxis, YAxis, Tooltip, ResponsiveContainer, CartesianGrid } from 'recharts';
import { useReducedMotion } from 'motion/react';
import { AlertTriangle } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { AccentLine, SectionHeader } from './DividendsSharedUI';
import { TimePeriodSelector } from './TimePeriodSelector';
import { useCurrencyFormatter } from '../hooks/use-currency-formatter';
import { getCurrencySymbol } from '@/lib/currency';
import type { MonthlyDividendSummary, TimePeriod, DividendResolutionLevel } from '../types/portfolio.types';

interface DividendTrendChartProps {
    data: MonthlyDividendSummary[];
    isLoading?: boolean;
    resolution?: DividendResolutionLevel;
    currency?: string;
    mixed?: boolean;
    format?: (value: number | null | undefined) => string;
    compact?: (value: number) => string;
}

const MONTH_LABELS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];

const PERIOD_ORDER: TimePeriod[] = ['1D', '1W', '1M', '3M', '1Y', 'YTD', 'ALL'];

function getMinPeriodForResolution(resolution?: DividendResolutionLevel): TimePeriod {
    if (resolution === 'monthly') return '1M';
    if (resolution === 'weekly') return '1W';
    if (resolution === 'quarterly') return '3M';
    if (resolution === 'daily') return '1D';
    return '1W';
}

function isPeriodAllowed(period: TimePeriod, minPeriod: TimePeriod): boolean {
    const pIdx = PERIOD_ORDER.indexOf(period);
    const mIdx = PERIOD_ORDER.indexOf(minPeriod);
    if (pIdx === -1 || mIdx === -1) return true;
    return pIdx >= mIdx;
}

function filterByPeriod(
    data: Array<{ fiscal_year: number; fiscal_month: number; total_amount: number }>,
    period: TimePeriod,
): Array<{ fiscal_year: number; fiscal_month: number; total_amount: number }> {
    const now = new Date();
    const currentYear = now.getFullYear();
    const currentMonth = now.getMonth() + 1; // 1-12

    if (period === 'ALL') {
        return data;
    }
    if (period === 'YTD') {
        return data.filter((d) => d.fiscal_year === currentYear);
    }
    if (period === '1Y') {
        const result = [];
        for (let i = 0; i < 12; i++) {
            let m = currentMonth - i;
            let y = currentYear;
            if (m <= 0) {
                m += 12;
                y -= 1;
            }
            const found = data.find((d) => d.fiscal_year === y && d.fiscal_month === m);
            if (found) {
                result.push(found);
            }
        }
        return result.reverse();
    }
    if (period === '1M') {
        const found = data.filter((d) => d.fiscal_year === currentYear && d.fiscal_month === currentMonth);
        if (found.length > 0) return found;
        return data.slice(-1);
    }
    if (period === '1W') {
        return data.slice(-1);
    }
    return data;
}

export function DividendTrendChart({
    data,
    isLoading,
    resolution,
    currency,
    mixed,
    format,
    compact,
}: DividendTrendChartProps) {
    const reduceMotion = useReducedMotion();
    const fallbackFormat = useCurrencyFormatter();
    const formatAmount = format ?? fallbackFormat;
    const isMixed = mixed ?? false;
    const code = currency ?? 'USD';
    const compactAmount =
        compact ??
        ((value: number) =>
            isMixed
                ? `≈${value.toLocaleString(undefined, { maximumFractionDigits: 0 })}`
                : `${getCurrencySymbol(code)}${value.toLocaleString(undefined, { maximumFractionDigits: 0 })}`);
    const minPeriod = getMinPeriodForResolution(resolution);
    const [period, setPeriod] = useState<TimePeriod>('1Y');
    const [selectedIndex, setSelectedIndex] = useState<number | null>(null);

    useEffect(() => {
        if (!isPeriodAllowed(period, minPeriod)) {
            setPeriod(minPeriod);
        }
    }, [minPeriod, period]);

    useEffect(() => {
        setSelectedIndex(null);
    }, [period]);

    const filteredData = useMemo(() => {
        if (!data || data.length === 0) return [];
        const sorted = [...data].sort((a, b) => a.fiscal_year - b.fiscal_year || a.fiscal_month - b.fiscal_month);
        return filterByPeriod(sorted, period);
    }, [data, period]);

    if (isLoading) {
        return (
            <div className="panel-solid p-6 relative overflow-hidden">
                <AccentLine />
                <SectionHeader title="Monthly Dividend Income" subtitle="Portfolio income trend" />
                <div className="h-[250px] rounded-xl bg-white/5 glass-shimmer" />
            </div>
        );
    }

    const chartData = filteredData.map((d) => {
        const now = new Date();
        const currentYear = now.getFullYear();
        const showYear = period === 'ALL' || period === '1Y' || d.fiscal_year !== currentYear;
        return {
            name: `${MONTH_LABELS[d.fiscal_month - 1] || d.fiscal_month} '${String(d.fiscal_year).slice(-2)}`,
            income: d.total_amount,
            shortName: showYear
                ? `${MONTH_LABELS[d.fiscal_month - 1] || d.fiscal_month}'${String(d.fiscal_year).slice(-2)}`
                : `${MONTH_LABELS[d.fiscal_month - 1] || d.fiscal_month}`,
        };
    });
    const selectedRow = selectedIndex != null ? chartData[selectedIndex] : null;

    return (
        <div className="panel-solid p-6 overflow-visible relative">
            <AccentLine />
            <SectionHeader
                title="Monthly Dividend Income"
                subtitle={`Portfolio income trend · monthly${isMixed ? ' · mixed currencies' : ` · ${code}`}`}
                action={
                    <div className="no-scrollbar max-w-full overflow-x-auto">
                        <TimePeriodSelector value={period} onChange={setPeriod} resolution={resolution} />
                    </div>
                }
            />
            {resolution === 'monthly' && (
                <div className="flex items-start gap-2 mb-3 p-2.5 rounded-lg bg-amber-500/[0.06] border border-amber-500/20">
                    <AlertTriangle className="h-3.5 w-3.5 text-amber-400 flex-shrink-0 mt-0.5" aria-hidden="true" />
                    <p className="text-[11px] text-white/60 leading-relaxed">
                        Dividend data is reported monthly or at statement level. Timeframes below 1M
                        are disabled.
                    </p>
                </div>
            )}
            <div className="h-[250px]">
                {chartData.length === 0 ? (
                    <div className="h-full flex items-center justify-center">
                        <p className="text-sm text-white/60 italic">No dividend data for selected period</p>
                    </div>
                ) : (
                    <ResponsiveContainer width="100%" height="100%">
                        <BarChart data={chartData}>
                            <CartesianGrid strokeDasharray="3 3" stroke="rgba(255,255,255,0.06)" />
                            <XAxis
                                dataKey="shortName"
                                stroke="rgba(255,255,255,0.5)"
                                tick={{ fill: 'rgba(255,255,255,0.5)', fontSize: 10 }}
                            />
                            <YAxis
                                stroke="rgba(255,255,255,0.5)"
                                tick={{ fill: 'rgba(255,255,255,0.5)', fontSize: 10 }}
                                tickFormatter={compactAmount}
                            />
                            <Tooltip
                                contentStyle={{
                                    background: 'rgba(12,15,28,0.96)',
                                    border: '1px solid rgba(255,255,255,0.1)',
                                    borderRadius: '12px',
                                    boxShadow: '0 12px 32px rgba(0,0,0,0.45)',
                                }}
                                labelStyle={{ color: 'rgba(255,255,255,0.7)', fontSize: 12 }}
                                itemStyle={{ fontSize: 13 }}
                                cursor={{ fill: 'rgba(129,140,248,0.08)' }}
                                formatter={(value) => [formatAmount(Number(value)), 'Income']}
                                labelFormatter={(label, payload) => {
                                    if (payload && payload[0]) {
                                        return payload[0].payload.name;
                                    }
                                    return label;
                                }}
                            />
                            <Bar
                                dataKey="income"
                                fill="#818cf8"
                                radius={[4, 4, 0, 0]}
                                maxBarSize={40}
                                cursor="pointer"
                                activeBar={{ fill: '#c7d2fe' }}
                                onClick={(_data, index) => setSelectedIndex(index)}
                                isAnimationActive={!reduceMotion}
                                animationDuration={450}
                            >
                                {chartData.map((row, index) => (
                                    <Cell
                                        key={row.name}
                                        fill={selectedIndex === index ? '#a5b4fc' : '#818cf8'}
                                    />
                                ))}
                            </Bar>
                        </BarChart>
                    </ResponsiveContainer>
                )}
            </div>

            {selectedRow && (
                <div className="mt-3 flex flex-wrap items-center gap-x-4 gap-y-1 rounded-lg border border-indigo-400/20 bg-indigo-500/[0.06] px-3 py-2 text-xs">
                    <span className="font-bold text-white">{selectedRow.name}</span>
                    <span className="text-white/70">Income {formatAmount(selectedRow.income)}</span>
                    <Button
                        type="button"
                        variant="ghost"
                        size="sm"
                        className="ml-auto h-auto px-1 text-[11px] text-white/50 hover:text-white"
                        onClick={() => setSelectedIndex(null)}
                    >
                        Clear
                    </Button>
                </div>
            )}

            <table className="sr-only">
                <caption>Monthly dividend income data</caption>
                <thead>
                    <tr>
                        <th>Month</th>
                        <th>Income</th>
                    </tr>
                </thead>
                <tbody>
                    {chartData.map((row) => (
                        <tr key={row.name}>
                            <td>{row.name}</td>
                            <td>{formatAmount(row.income)}</td>
                        </tr>
                    ))}
                </tbody>
            </table>
        </div>
    );
}
