'use client';

import { useEffect, useRef } from 'react';
import { X } from 'lucide-react';
import { useReducedMotion } from 'motion/react';
import { BarChart, Bar, XAxis, YAxis, Tooltip, ResponsiveContainer, CartesianGrid } from 'recharts';
import { Button } from '@/components/ui/button';
import { useDividendHoldingDetail } from '../hooks/usePortfolio';
import { getDateAxis, formatAxisTick } from '@/lib/chart-time-axis';
import { useChartWidth } from '@/lib/use-chart-width';
import { useCurrencyFormatter } from '../hooks/use-currency-formatter';

interface DividendDetailDrawerProps {
    symbol: string | null;
    accountIds?: number[];
    onClose: () => void;
    format?: (value: number | null | undefined) => string;
}

function pct(value: number | null | undefined): number | null {
    if (value == null) return null;
    return Math.abs(value) <= 1 ? value * 100 : value;
}

function paymentDate(value: string): string {
    const date = new Date(value + 'T00:00:00');
    return Number.isNaN(date.getTime())
        ? value
        : date.toLocaleDateString(undefined, { month: 'short', day: 'numeric', year: 'numeric' });
}

export function DividendDetailDrawer({ symbol, accountIds, onClose, format }: DividendDetailDrawerProps) {
    const { ref: widthRef, width: chartWidth } = useChartWidth();
    const { data, isLoading, error } = useDividendHoldingDetail(symbol, accountIds);
    const fallbackFormat = useCurrencyFormatter();
    const amount = format ?? fallbackFormat;
    const reduceMotion = useReducedMotion();
    const closeRef = useRef<HTMLButtonElement>(null);

    useEffect(() => {
        const handleEsc = (e: KeyboardEvent) => {
            if (e.key === 'Escape') onClose();
        };
        document.addEventListener('keydown', handleEsc);
        return () => document.removeEventListener('keydown', handleEsc);
    }, [onClose]);

    useEffect(() => {
        if (symbol) closeRef.current?.focus();
    }, [symbol]);

    if (!symbol) return null;

    const dividendChartData = data?.dividend_history.map((d) => ({ ...d, date: d.date.slice(0, 7) })) ?? [];
    const dividendAxis = getDateAxis('ALL', dividendChartData.map((d) => d.date), { widthPx: chartWidth });

    return (
        <>
            <div className="fixed inset-0 bg-black/40 z-40" onClick={onClose} aria-hidden="true" />
            <div
                className="fixed right-0 top-0 bottom-0 w-full max-w-md bg-[#0a0a1a] border-l border-white/10 z-50 overflow-y-auto"
                role="dialog"
                aria-modal="true"
                aria-label={`${symbol} dividend details`}
            >
                <div className="p-6">
                    <div className="flex items-center justify-between mb-6">
                        <h2 className="text-xl font-black text-white tracking-tight">{symbol}</h2>
                        <Button
                            ref={closeRef}
                            type="button"
                            variant="ghost"
                            size="icon"
                            onClick={onClose}
                            aria-label="Close dividend details"
                            className="h-8 w-8 text-white/60 hover:text-white"
                        >
                            <X className="h-5 w-5" aria-hidden="true" />
                        </Button>
                    </div>

                    {isLoading && (
                        <div className="space-y-4">
                            {Array.from({ length: 6 }).map((_, i) => (
                                <div key={i} className="h-12 rounded-2xl bg-white/5 glass-shimmer" />
                            ))}
                        </div>
                    )}

                    {error && (
                        <div className="panel-solid p-8 relative overflow-hidden text-center">
                            <p className="text-sm text-financial-down">Failed to load holding details. Retry.</p>
                        </div>
                    )}

                    {data && (
                        <div className="space-y-6">
                            {/* Income Summary */}
                            <div className="panel-solid p-5 relative overflow-hidden">
                                <p className="glass-overline">Income Summary</p>
                                <div className="grid grid-cols-2 gap-3 mt-3">
                                    <MetricRow label="Trailing 12M" value={amount(data.income.trailing_12m)} />
                                    <MetricRow label="Forward Est." value={amount(data.income.forward)} />
                                    <MetricRow label="YTD" value={amount(data.income.ytd)} />
                                    <MetricRow label="Yield on Cost" value={data.income.yield_on_cost != null ? `${data.income.yield_on_cost.toFixed(2)}%` : '—'} />
                                    <MetricRow label="Market Value" value={amount(data.income.market_value)} />
                                    <MetricRow label="Cost Basis" value={amount(data.income.cost_basis)} />
                                </div>
                            </div>

                            {/* Quality Metrics */}
                            <div className="panel-solid p-5 relative overflow-hidden">
                                <p className="glass-overline">Quality Metrics</p>
                                {data.quality_metrics ? (
                                    <div className="grid grid-cols-2 gap-3 mt-3">
                                        <MetricRow label="Safety" value={data.quality_metrics.safety_score != null ? data.quality_metrics.safety_score.toFixed(1) : '—'} />
                                        <MetricRow label="Payout Ratio" value={data.quality_metrics.payout_ratio != null ? `${pct(data.quality_metrics.payout_ratio)!.toFixed(1)}%` : '—'} />
                                        <MetricRow label="Growth 5Y" value={data.quality_metrics.growth_5yr != null ? `${data.quality_metrics.growth_5yr.toFixed(2)}%` : '—'} />
                                        <MetricRow label="Inc. Streak" value={data.quality_metrics.increase_streak != null ? `${data.quality_metrics.increase_streak}y` : '—'} />
                                        <MetricRow label="Current Yield" value={
                                            data.income.market_value > 0 && data.income.forward > 0
                                                ? `${((data.income.forward / data.income.market_value) * 100).toFixed(2)}%`
                                                : data.quality_metrics.current_yield != null
                                                  ? `${pct(data.quality_metrics.current_yield)!.toFixed(2)}%`
                                                  : '—'
                                        } />
                                    </div>
                                ) : (
                                    <p className="text-sm italic text-white/60 mt-3">No quality data available</p>
                                )}
                            </div>

                            {/* Dividend History Chart */}
                            {data.dividend_history.length > 0 && (
                                <div className="panel-solid p-5 relative overflow-hidden">
                                    <p className="glass-overline">Dividend History</p>
                                    <div ref={widthRef} className="h-36 mt-3">
                                        <ResponsiveContainer width="100%" height="100%">
                                            <BarChart data={dividendChartData}>
                                                <CartesianGrid strokeDasharray="3 3" stroke="rgba(255,255,255,0.06)" />
                                                <XAxis dataKey="date" stroke="rgba(255,255,255,0.5)" tick={{ fill: 'rgba(255,255,255,0.5)', fontSize: 10 }} ticks={dividendAxis.ticks} tickFormatter={(val: string) => formatAxisTick(val, dividendAxis.tickFormat)} axisLine={false} tickLine={false} />
                                                <YAxis stroke="rgba(255,255,255,0.5)" tick={{ fill: 'rgba(255,255,255,0.5)', fontSize: 10 }} axisLine={false} tickLine={false} />
                                                <Tooltip
                                                    contentStyle={{ backgroundColor: '#111827', border: '1px solid #334155', borderRadius: 8, fontSize: 12 }}
                                                />
                                                <Bar dataKey="amount" fill="#818cf8" radius={[4, 4, 0, 0]} isAnimationActive={!reduceMotion} animationDuration={450} />
                                            </BarChart>
                                        </ResponsiveContainer>
                                    </div>
                                </div>
                            )}

                            {/* Recent Payments */}
                            {data.recent_payments.length > 0 && (
                                <div className="panel-solid p-5 relative overflow-hidden">
                                    <p className="glass-overline">Recent Payments</p>
                                    <div className="space-y-1 mt-3">
                                        {data.recent_payments.map((p, i) => (
                                            <div key={i} className="flex items-center justify-between text-xs py-2 border-b border-white/[0.06] last:border-0">
                                                <span className="text-white/60">{paymentDate(p.payment_date)}</span>
                                                <div className="text-right">
                                                    <span className="font-black text-white">{amount(p.amount)}</span>
                                                    {p.shares_held != null && (
                                                        <span className="ml-2 text-white/50">{p.shares_held} shares</span>
                                                    )}
                                                </div>
                                            </div>
                                        ))}
                                    </div>
                                </div>
                            )}
                        </div>
                    )}
                </div>
            </div>
        </>
    );
}

function MetricRow({ label, value }: { label: string; value: string }) {
    return (
        <div className="flex items-center justify-between py-1.5 border-b border-white/[0.06] last:border-0">
            <span className="text-xs text-white/60">{label}</span>
            <span className="text-xs text-white font-black tabular-nums">{value}</span>
        </div>
    );
}
