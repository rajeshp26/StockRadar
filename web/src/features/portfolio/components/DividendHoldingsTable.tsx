'use client';

import { useState, useMemo } from 'react';
import { cn } from '@/lib/utils';
import { Search, ChevronDown, ChevronUp } from 'lucide-react';
import { Input } from '@/components/ui/input';
import { Button } from '@/components/ui/button';
import {
    Select,
    SelectContent,
    SelectItem,
    SelectTrigger,
    SelectValue,
} from '@/components/ui/select';
import { useCurrencyFormatter } from '../hooks/use-currency-formatter';
import type { PortfolioDividendHolding } from '../types/portfolio.types';

interface DividendHoldingsTableProps {
    data: PortfolioDividendHolding[];
    onSelect: (symbol: string) => void;
    format?: (value: number | null | undefined) => string;
    accountNameById?: Map<number, string>;
    accountTypeById?: Map<number, string>;
}

const EMPTY_ACCOUNTS = new Map<number, string>();

type SortKey =
    | 'symbol'
    | 'forward_income'
    | 'trailing_12m_income'
    | 'current_yield'
    | 'forward_yield_on_cost'
    | 'safety_score';

const PAGE_SIZE = 25;

function formatPct(v: number | null | undefined): string {
    return v != null ? `${v.toFixed(2)}%` : '—';
}

/** Payout ratios are stored as a fraction in some rows, a percent in others. */
function payoutPct(v: number | null | undefined): number | null {
    if (v == null) return null;
    return Math.abs(v) <= 1 ? v * 100 : v;
}

function formatDate(value: string | null | undefined): string {
    if (!value) return '—';
    const date = new Date(value + 'T00:00:00');
    if (Number.isNaN(date.getTime())) return value;
    return date.toLocaleDateString(undefined, { month: 'short', day: 'numeric', year: 'numeric' });
}

export function DividendHoldingsTable({
    data,
    onSelect,
    format,
    accountNameById,
    accountTypeById,
}: DividendHoldingsTableProps) {
    const fallbackFormat = useCurrencyFormatter();
    const amount = format ?? fallbackFormat;
    const names = accountNameById ?? EMPTY_ACCOUNTS;
    const types = accountTypeById ?? EMPTY_ACCOUNTS;
    const [search, setSearch] = useState('');
    const [sectorFilter, setSectorFilter] = useState<string>('');
    const [sortKey, setSortKey] = useState<SortKey>('forward_income');
    const [sortAsc, setSortAsc] = useState(false);
    const [payersOnly, setPayersOnly] = useState(true);
    const [page, setPage] = useState(1);

    const sectors = useMemo(() => {
        const set = new Set(data.map((h) => h.sector).filter(Boolean));
        return Array.from(set).sort() as string[];
    }, [data]);

    const payerCount = useMemo(
        () =>
            data.filter(
                (h) => h.forward_income > 0 || h.trailing_12m_income > 0 || h.next_event != null,
            ).length,
        [data],
    );

    const filtered = useMemo(() => {
        let result = [...data];
        if (payersOnly) {
            result = result.filter(
                (h) => h.forward_income > 0 || h.trailing_12m_income > 0 || h.next_event != null,
            );
        }
        if (search) {
            const q = search.toLowerCase();
            result = result.filter(
                (h) =>
                    h.symbol.toLowerCase().includes(q) || h.company_name.toLowerCase().includes(q),
            );
        }
        if (sectorFilter) {
            result = result.filter((h) => h.sector === sectorFilter);
        }
        result.sort((a, b) => {
            const aVal = a[sortKey] ?? 0;
            const bVal = b[sortKey] ?? 0;
            if (typeof aVal === 'string' && typeof bVal === 'string') {
                return sortAsc ? aVal.localeCompare(bVal) : bVal.localeCompare(aVal);
            }
            return sortAsc ? (aVal as number) - (bVal as number) : (bVal as number) - (aVal as number);
        });
        return result;
    }, [data, search, sectorFilter, sortKey, sortAsc, payersOnly]);

    const pageCount = Math.max(1, Math.ceil(filtered.length / PAGE_SIZE));
    const currentPage = Math.min(page, pageCount);
    const start = (currentPage - 1) * PAGE_SIZE;
    const paged = filtered.slice(start, start + PAGE_SIZE);
    const end = Math.min(start + PAGE_SIZE, filtered.length);

    const toggleSort = (key: SortKey) => {
        if (sortKey === key) {
            setSortAsc(!sortAsc);
        } else {
            setSortKey(key);
            setSortAsc(false);
        }
        setPage(1);
    };

    const SortIcon = ({ col }: { col: SortKey }) => {
        if (sortKey !== col) return null;
        return sortAsc ? (
            <ChevronUp className="ml-0.5 inline h-3 w-3" />
        ) : (
            <ChevronDown className="ml-0.5 inline h-3 w-3" />
        );
    };

    const rowYield = (h: PortfolioDividendHolding): number | null =>
        h.market_value > 0 && h.forward_income > 0
            ? (h.forward_income / h.market_value) * 100
            : null;

    const ariaSortFor = (key: SortKey): 'ascending' | 'descending' | 'none' =>
        sortKey === key ? (sortAsc ? 'ascending' : 'descending') : 'none';

    return (
        <div className="space-y-3">
            <div className="flex flex-wrap items-center gap-2">
                <div className="relative min-w-[150px] max-w-xs flex-1">
                    <Search className="absolute left-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-white/40" aria-hidden="true" />
                    <Input
                        type="text"
                        aria-label="Search dividend holdings"
                        placeholder="Search symbol or name..."
                        value={search}
                        onChange={(e) => {
                            setSearch(e.target.value);
                            setPage(1);
                        }}
                        className="glass-input h-10 pl-8 text-xs sm:h-8"
                    />
                </div>
                <Select
                    value={sectorFilter || 'all'}
                    onValueChange={(value) => {
                        setSectorFilter(value === 'all' ? '' : value);
                        setPage(1);
                    }}
                >
                    <SelectTrigger
                        aria-label="Filter dividend holdings by sector"
                        className="glass-input h-10 w-[160px] text-xs sm:h-8"
                    >
                        <SelectValue placeholder="All sectors" />
                    </SelectTrigger>
                    <SelectContent>
                        <SelectItem value="all">All sectors</SelectItem>
                        {sectors.map((s) => (
                            <SelectItem key={s} value={s}>
                                {s}
                            </SelectItem>
                        ))}
                    </SelectContent>
                </Select>
                <Button
                    type="button"
                    variant="outline"
                    size="sm"
                    aria-pressed={payersOnly}
                    onClick={() => {
                        setPayersOnly((value) => !value);
                        setPage(1);
                    }}
                    className={cn(
                        'glass-button-secondary h-10 text-[11px] sm:h-8',
                        payersOnly && 'border-indigo-400/40 bg-indigo-500/10 text-white',
                    )}
                >
                    {payersOnly ? 'Payers only' : 'Showing all'}
                </Button>
                <span className="text-[11px] text-white/60">
                    {filtered.length}{' '}
                    {payersOnly
                        ? filtered.length === 1
                            ? 'payer'
                            : 'payers'
                        : filtered.length === 1
                          ? 'holding'
                          : 'holdings'}
                    {payersOnly && payerCount !== data.length ? ` of ${data.length}` : ''}
                </span>
            </div>

            {/* Desktop table */}
            <div className="hidden overflow-x-auto sm:block">
                <table className="w-full text-xs" aria-label="Dividend holdings">
                    <thead>
                        <tr className="border-b border-white/10">
                            <Th ariaSort={ariaSortFor('symbol')} onClick={() => toggleSort('symbol')}>
                                Symbol <SortIcon col="symbol" />
                            </Th>
                            <Th>Name</Th>
                            <Th>Sector</Th>
                            <Th numeric>Qty</Th>
                            <Th numeric>Mkt Value</Th>
                            <Th numeric ariaSort={ariaSortFor('forward_income')} onClick={() => toggleSort('forward_income')}>
                                Fwd Income <SortIcon col="forward_income" />
                            </Th>
                            <Th numeric ariaSort={ariaSortFor('trailing_12m_income')} onClick={() => toggleSort('trailing_12m_income')}>
                                Trailing 12M <SortIcon col="trailing_12m_income" />
                            </Th>
                            <Th numeric ariaSort={ariaSortFor('current_yield')} onClick={() => toggleSort('current_yield')}>
                                Yield <SortIcon col="current_yield" />
                            </Th>
                            <Th numeric ariaSort={ariaSortFor('forward_yield_on_cost')} onClick={() => toggleSort('forward_yield_on_cost')}>
                                YoC <SortIcon col="forward_yield_on_cost" />
                            </Th>
                            <Th numeric>Payout</Th>
                            <Th numeric>Streak</Th>
                            <Th numeric ariaSort={ariaSortFor('safety_score')} onClick={() => toggleSort('safety_score')}>
                                Safety <SortIcon col="safety_score" />
                            </Th>
                            <Th>Next Event</Th>
                        </tr>
                    </thead>
                    <tbody>
                        {paged.map((h) => {
                            const accountName = names.get(h.account_id);
                            return (
                                <tr
                                    key={`${h.account_id}-${h.symbol}`}
                                    onClick={() => onSelect(h.symbol)}
                                    className="cursor-pointer border-b border-white/[0.06] transition-colors hover:bg-white/5"
                                >
                                    <Td className="font-black text-white">
                                        <span className="block font-mono">{h.symbol}</span>
                                        {accountName && (
                                            <span className="block max-w-[120px] truncate text-[9px] font-medium text-white/50">
                                                {accountName}
                                            </span>
                                        )}
                                    </Td>
                                    <Td className="max-w-[140px] truncate text-white/70">{h.company_name}</Td>
                                    <Td className="text-white/50">{h.sector || '—'}</Td>
                                    <Td numeric>{h.quantity.toLocaleString()}</Td>
                                    <Td numeric className="text-white/70">{amount(h.market_value)}</Td>
                                    <Td numeric className="font-bold text-white">{amount(h.forward_income)}</Td>
                                    <Td numeric className="text-white/80">{amount(h.trailing_12m_income)}</Td>
                                    <Td numeric>{formatPct(rowYield(h))}</Td>
                                    <Td numeric>{formatPct(h.forward_yield_on_cost)}</Td>
                                    <Td numeric>{formatPct(payoutPct(h.payout_ratio))}</Td>
                                    <Td numeric>{h.increase_streak != null ? `${h.increase_streak}y` : '—'}</Td>
                                    <Td numeric>
                                        {h.safety_score != null ? (
                                            <span
                                                className={cn(
                                                    'font-black',
                                                    h.safety_score >= 70
                                                        ? 'text-financial-up'
                                                        : h.safety_score >= 40
                                                          ? 'text-amber-400'
                                                          : 'text-financial-down',
                                                )}
                                            >
                                                {h.safety_score.toFixed(0)}
                                            </span>
                                        ) : (
                                            '—'
                                        )}
                                    </Td>
                                    <Td>
                                        <span className="whitespace-nowrap text-[10px] text-white/60">
                                            {formatDate(h.next_event?.ex_dividend_date)}
                                        </span>
                                    </Td>
                                </tr>
                            );
                        })}
                    </tbody>
                </table>
            </div>

            {/* Mobile cards */}
            <div className="space-y-2 sm:hidden">
                {paged.map((h) => {
                    const accountName = names.get(h.account_id);
                    const accountLabel = types.get(h.account_id) ?? accountName;
                    return (
                        <Button
                            key={`${h.account_id}-${h.symbol}`}
                            type="button"
                            variant="ghost"
                            onClick={() => onSelect(h.symbol)}
                            className="h-auto w-full flex-col items-stretch justify-start rounded-xl border border-white/[0.06] bg-white/[0.03] px-3 py-2.5 text-left hover:bg-white/[0.06]"
                        >
                            <div className="flex w-full items-start justify-between gap-3">
                                <div className="min-w-0">
                                    <div className="flex items-baseline gap-2">
                                        <span className="font-mono text-sm font-bold text-white">{h.symbol}</span>
                                        <span className="truncate text-xs text-white/60">{h.company_name}</span>
                                    </div>
                                    <p className="mt-0.5 truncate text-[10px] text-white/50">
                                        {h.sector || '—'}
                                        {accountLabel ? ` · ${accountLabel}` : ''}
                                    </p>
                                </div>
                                <div className="shrink-0 text-right">
                                    <p className="text-sm font-bold tabular-nums text-white">
                                        {amount(h.forward_income)}
                                    </p>
                                    <p className="text-[10px] tabular-nums text-white/60">
                                        {amount(h.market_value)} · {formatPct(rowYield(h))}
                                    </p>
                                </div>
                            </div>
                            {h.next_event && (
                                <p className="mt-1 text-[10px] text-white/50">
                                    Next ex: {formatDate(h.next_event.ex_dividend_date)}
                                </p>
                            )}
                        </Button>
                    );
                })}
            </div>

            {filtered.length === 0 && (
                <p className="py-6 text-center text-xs text-white/60">
                    No holdings match your search.
                </p>
            )}

            {filtered.length > 0 && (
                <div className="flex flex-wrap items-center justify-between gap-2 pt-1">
                    <p className="text-[11px] text-white/60">
                        Showing {start + 1}–{end} of {filtered.length}
                    </p>
                    <div className="flex items-center gap-2">
                        <Button
                            type="button"
                            variant="outline"
                            size="sm"
                            className="glass-button-secondary h-9 text-[11px] sm:h-7"
                            disabled={currentPage <= 1}
                            onClick={() => setPage((p) => Math.max(1, p - 1))}
                        >
                            Previous
                        </Button>
                        <span className="text-[11px] text-white/60">
                            Page {currentPage} of {pageCount}
                        </span>
                        <Button
                            type="button"
                            variant="outline"
                            size="sm"
                            className="glass-button-secondary h-9 text-[11px] sm:h-7"
                            disabled={currentPage >= pageCount}
                            onClick={() => setPage((p) => Math.min(pageCount, p + 1))}
                        >
                            Next
                        </Button>
                    </div>
                </div>
            )}
        </div>
    );
}

function Th({
    children,
    numeric,
    onClick,
    ariaSort,
}: {
    children: React.ReactNode;
    numeric?: boolean;
    onClick?: () => void;
    ariaSort?: 'ascending' | 'descending' | 'none';
}) {
    return (
        <th
            aria-sort={ariaSort}
            onClick={onClick}
            tabIndex={onClick ? 0 : undefined}
            onKeyDown={
                onClick
                    ? (event) => {
                          if (event.key === 'Enter' || event.key === ' ') {
                              event.preventDefault();
                              onClick();
                          }
                      }
                    : undefined
            }
            className={cn(
                'select-none px-2 py-2 text-left text-[10px] font-black uppercase tracking-widest text-white/60',
                numeric && 'text-right',
                onClick &&
                    'cursor-pointer hover:text-white focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-indigo-400/60',
            )}
        >
            {children}
        </th>
    );
}

function Td({
    children,
    numeric,
    className,
}: {
    children: React.ReactNode;
    numeric?: boolean;
    className?: string;
}) {
    return (
        <td className={cn('px-2 py-2 text-xs', numeric && 'text-right tabular-nums', className)}>
            {children}
        </td>
    );
}
