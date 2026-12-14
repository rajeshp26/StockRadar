'use client';

import { useMemo, useRef, useState } from 'react';
import { AnimatePresence, motion, useReducedMotion } from 'motion/react';
import { cn } from '@/lib/utils';
import { formatCurrency } from '@/lib/currency';
import type { AllocationSegment, TypeAllocationSegment } from '../types/portfolio.types';
import {
    buildAllocationRows,
    computeAllocationMetrics,
    computeTypeShares,
    type AllocationRow,
} from '../lib/allocation-breakdown';

export type { AllocationRow as CombinedRow } from '../lib/allocation-breakdown';

const CX = 140;
const CY = 140;
const OUTER_R = 120;
const INNER_R = 73;
const LABEL_R = (OUTER_R + INNER_R) / 2;
const POP_DISTANCE = 5;
const SWATCH_COUNT = 12;

const UNCLASSIFIED_RE = /^(unknown|unclassified|n\/a)$/i;

function isUnclassified(sector: string): boolean {
    return UNCLASSIFIED_RE.test(sector.trim());
}

function sectorLabel(sector: string): string {
    return isUnclassified(sector) ? 'Unclassified' : sector;
}

/** Unrealized return for a row: gain/loss divided by its cost basis. */
function sectorReturn(row: AllocationRow): number | null {
    const cost = row.value - row.gain_loss;
    if (!Number.isFinite(cost) || cost <= 0) return null;
    return (row.gain_loss / cost) * 100;
}

interface AllocationOverviewCardProps {
    types: TypeAllocationSegment[];
    segments: AllocationSegment[];
    totalValue: number;
    currency?: string | null;
    /** The same card renders portfolio allocation and dividend income composition. */
    mode?: 'allocation' | 'income';
    /** True when amounts mix currencies without FX conversion. */
    mixedCurrency?: boolean;
}

type DonutRow = AllocationRow & {
    colorIndex: number;
    unclassified: boolean;
};

function polarToCartesian(cx: number, cy: number, r: number, angleDeg: number) {
    const rad = ((angleDeg - 90) * Math.PI) / 180;
    return { x: cx + r * Math.cos(rad), y: cy + r * Math.sin(rad) };
}

function createDonutSlicePath(
    cx: number,
    cy: number,
    outerR: number,
    innerR: number,
    startAngle: number,
    endAngle: number,
): string {
    const outerStart = polarToCartesian(cx, cy, outerR, startAngle);
    const outerEnd = polarToCartesian(cx, cy, outerR, endAngle);
    const innerStart = polarToCartesian(cx, cy, innerR, startAngle);
    const innerEnd = polarToCartesian(cx, cy, innerR, endAngle);
    const largeArcFlag = endAngle - startAngle > 180 ? 1 : 0;

    return [
        `M ${outerStart.x} ${outerStart.y}`,
        `A ${outerR} ${outerR} 0 ${largeArcFlag} 1 ${outerEnd.x} ${outerEnd.y}`,
        `L ${innerEnd.x} ${innerEnd.y}`,
        `A ${innerR} ${innerR} 0 ${largeArcFlag} 0 ${innerStart.x} ${innerStart.y}`,
        'Z',
    ].join(' ');
}

function popVector(angleDeg: number, distance: number) {
    const rad = ((angleDeg - 90) * Math.PI) / 180;
    return { x: Math.cos(rad) * distance, y: Math.sin(rad) * distance };
}

export function AllocationOverviewCard({
    types,
    segments,
    totalValue,
    currency,
    mode = 'allocation',
    mixedCurrency = false,
}: AllocationOverviewCardProps) {
    const isIncome = mode === 'income';
    const Heading = isIncome ? 'h3' : 'h2';
    const reduce = useReducedMotion();
    const [hoverKey, setHoverKey] = useState<string | null>(null);
    const [selectKey, setSelectKey] = useState<string | null>(null);
    const stageRef = useRef<HTMLDivElement>(null);

    const { rows, metrics, typeShares, dominantTypeKey, duplicateSectors } = useMemo(() => {
        const built: DonutRow[] = buildAllocationRows(types, segments).map((row, i) => ({
            ...row,
            colorIndex: i % SWATCH_COUNT,
            unclassified: isUnclassified(row.sector),
        }));
        const shares = computeTypeShares(built);
        const counts = new Map<string, number>();
        for (const row of built) {
            const label = sectorLabel(row.sector);
            counts.set(label, (counts.get(label) ?? 0) + 1);
        }
        return {
            rows: built,
            metrics: computeAllocationMetrics(built),
            typeShares: shares,
            dominantTypeKey: shares[0]?.key,
            duplicateSectors: new Set(
                [...counts.entries()].filter(([, count]) => count > 1).map(([label]) => label),
            ),
        };
    }, [types, segments]);

    // Hover wins while the pointer is over the chart; selection survives pointer leave,
    // so a tap on a slice keeps the center readout on that slice.
    const activeKey = hoverKey ?? selectKey;
    const activeRow = rows.find((r) => r.key === activeKey) ?? null;

    const visibleSlices = rows.filter((r) => r.pct > 0);
    const totalPct = visibleSlices.reduce((sum, r) => sum + r.pct, 0);
    const hasTypedRows = typeShares.length > 0;

    const total = totalValue > 0 ? totalValue : rows.reduce((sum, r) => sum + r.value, 0);
    const mixedTypes = typeShares.length > 1;
    const showReturn = !isIncome;

    const copy = isIncome
        ? {
              eyebrow: 'Income by sector',
              title: 'Forward Income by Sector',
              subtitle: `Annualized forward income${mixedCurrency ? ' · mixed currencies' : ''}`,
              totalLabel: 'Forward income',
              centerLabel: 'Annual income',
              valueHeader: 'Income',
              fallbackCountLabel: 'Income payers',
              concentrationLabel: 'Top 5 income share',
              concentrationSuffix: 'of forward income across',
              caption: 'Sector forward income by share, annualized income, and payer count.',
          }
        : {
              eyebrow: 'Allocation',
              title: 'Sector & Asset Classes',
              subtitle: 'Market value of holdings · excludes cash',
              totalLabel: 'Invested assets',
              centerLabel: 'Invested',
              valueHeader: 'Value',
              fallbackCountLabel: 'Holdings',
              concentrationLabel: 'Top 5 concentration',
              concentrationSuffix: 'of invested assets across',
              caption: 'Sector allocation by weight, market value, and unrealized return.',
          };

    const formatAmount = (
        value: number | null | undefined,
        options?: { minimumFractionDigits?: number; maximumFractionDigits?: number },
    ) => {
        if (value == null) return '—';
        const minimumFractionDigits = options?.minimumFractionDigits ?? 0;
        const maximumFractionDigits = options?.maximumFractionDigits ?? 0;
        if (mixedCurrency) {
            return `≈ ${value.toLocaleString(undefined, {
                minimumFractionDigits,
                maximumFractionDigits,
            })}`;
        }
        return formatCurrency(value, currency, { minimumFractionDigits, maximumFractionDigits });
    };

    const toggleSelect = (key: string) => setSelectKey((cur) => (cur === key ? null : key));
    const clearHover = () => setHoverKey(null);

    const onStageMove = (e: React.MouseEvent) => {
        const rect = stageRef.current?.getBoundingClientRect();
        if (!rect) return;

        // Deterministic hit-test: map pointer polar coords (viewBox space) onto the
        // RAW slice angle ranges (before gaps), so the ring band highlights exactly
        // one slice — no flicker across gap wedges or the inner/outer edges.
        const dx = ((e.clientX - rect.left) / rect.width) * 280 - CX;
        const dy = ((e.clientY - rect.top) / rect.height) * 280 - CY;
        const r = Math.hypot(dx, dy);
        if (r < INNER_R - 2 || r > OUTER_R + 6) {
            setHoverKey(null);
            return;
        }
        const pointerAngle = ((Math.atan2(dy, dx) * 180) / Math.PI + 90 + 360) % 360;
        let cursorAngle = 0;
        let hovered: string | null = null;
        for (const row of visibleSlices) {
            const rawEnd = cursorAngle + (row.pct / totalPct) * 360;
            if (pointerAngle >= cursorAngle && pointerAngle < rawEnd) {
                hovered = row.key;
                break;
            }
            cursorAngle = rawEnd;
        }
        // Float-safety: map the tail of the wrap gap to the last slice.
        setHoverKey(hovered ?? visibleSlices[visibleSlices.length - 1]?.key ?? null);
    };

    let currentAngle = 0;
    const slices = visibleSlices.map((row) => {
        const angleSpan = (row.pct / totalPct) * 360;
        const rawStart = currentAngle;
        const rawEnd = currentAngle + angleSpan;
        const gap = Math.min(1.05, angleSpan * 0.32);
        const startAngle = rawStart + gap;
        const endAngle = rawEnd - gap;
        const midAngle = rawStart + angleSpan / 2;
        const pop = popVector(midAngle, POP_DISTANCE);
        const label = polarToCartesian(CX, CY, LABEL_R, midAngle);
        currentAngle = rawEnd;

        return {
            row,
            d: createDonutSlicePath(CX, CY, OUTER_R, INNER_R, startAngle, endAngle),
            pop,
            label,
        };
    });

    const sliceActive = (key: string) => activeKey != null && activeKey === key;
    const anyActive = activeKey != null;

    return (
        <div className="panel-solid overflow-visible">
            <div className="relative z-10 p-6">
                {/* Header */}
                <div className="flex items-start justify-between gap-4 mb-5">
                    <div>
                        <p className="text-[10px] font-black uppercase tracking-widest text-white/60 mb-1">
                            {copy.eyebrow}
                        </p>
                        <Heading className="text-lg font-black tracking-tight text-white">
                            {copy.title}
                        </Heading>
                        <p className="mt-1 text-[11px] font-medium text-white/50">
                            {copy.subtitle}
                        </p>
                    </div>
                    <span className="hidden text-[10px] font-black uppercase tracking-widest text-white/50 whitespace-nowrap sm:inline">
                        Sorted by weight
                    </span>
                </div>

                {/* Metrics strip */}
                <div data-testid="assets-metrics" className="flex flex-wrap gap-3 mb-5">
                    {[
                        {
                            label: copy.totalLabel,
                            value: formatAmount(total),
                        },
                        ...(hasTypedRows
                            ? typeShares.map((t) => ({
                                  label: t.label,
                                  value: `${t.pct.toFixed(1)}%`,
                              }))
                            : [
                                  { label: 'Sectors', value: `${rows.length}` },
                                  { label: copy.fallbackCountLabel, value: `${metrics.holdingsCount}` },
                              ]),
                    ].map((m) => (
                        <div
                            key={m.label}
                            className="flex-1 min-w-[110px] rounded-xl border border-white/[0.06] bg-white/[0.03] px-3 py-2.5"
                        >
                            <p className="mb-1 text-[10px] font-bold uppercase tracking-widest text-white/60">
                                {m.label}
                            </p>
                            <p className="text-sm font-black text-white tabular-nums">{m.value}</p>
                        </div>
                    ))}
                </div>

                <div className="grid grid-cols-1 lg:grid-cols-[minmax(300px,0.9fr)_minmax(0,1.1fr)] gap-6">
                    {/* ── Left: donut ── */}
                    <div className="flex flex-col gap-5 min-w-0 lg:sticky lg:top-24 lg:self-start">
                        <div
                            ref={stageRef}
                            className="relative mx-auto w-full max-w-[300px] aspect-square select-none"
                            onMouseMove={onStageMove}
                            onMouseLeave={clearHover}
                        >
                            {/* stack-allow: inline-svg — donut geometry is data, not an icon */}<svg role="img" aria-label="Donut chart of sector and asset class allocation" viewBox="0 0 280 280" className="h-full w-full overflow-visible">
                                <circle
                                    className="fill-none"
                                    cx={CX}
                                    cy={CY}
                                    r={96}
                                    stroke="rgba(148,163,184,0.11)"
                                    strokeWidth={46}
                                />
                                {slices.map(({ row, d, pop }, i) => {
                                    const active = sliceActive(row.key);
                                    const dimmed = anyActive && !active;
                                    return (
                                        <motion.path
                                            key={row.key}
                                            d={d}
                                            fill={
                                                row.unclassified
                                                    ? 'var(--alloc-unclassified)'
                                                    : `var(--alloc-swatch-${row.colorIndex})`
                                            }
                                            className="alloc-slice"
                                            initial={reduce ? false : { opacity: 0 }}
                                            animate={{
                                                opacity: dimmed ? 0.28 : 1,
                                                x: active ? pop.x : 0,
                                                y: active ? pop.y : 0,
                                                scale: active ? 1.02 : 1,
                                            }}
                                            transition={
                                                reduce
                                                    ? { duration: 0 }
                                                    : {
                                                          opacity: { duration: 0.22, delay: i * 0.03 },
                                                          x: { type: 'spring', stiffness: 320, damping: 30 },
                                                          y: { type: 'spring', stiffness: 320, damping: 30 },
                                                          scale: { type: 'spring', stiffness: 320, damping: 30 },
                                                      }
                                            }
                                            onClick={() => toggleSelect(row.key)}
                                        />
                                    );
                                })}
                                {slices.map(({ row, label }) =>
                                    row.pct >= 5 ? (
                                        <text
                                            key={`label-${row.key}`}
                                            x={label.x}
                                            y={label.y}
                                            textAnchor="middle"
                                            dominantBaseline="middle"
                                            className="pointer-events-none"
                                            fill="#ffffff"
                                            fontSize={9.5}
                                            fontWeight={800}
                                            paintOrder="stroke"
                                            stroke="rgba(2,6,23,0.6)"
                                            strokeWidth={2.5}
                                        >
                                            {row.pct.toFixed(0)}%
                                        </text>
                                    ) : null
                                )}
                                <circle
                                    className="fill-none"
                                    cx={CX}
                                    cy={CY}
                                    r={70}
                                    stroke="rgba(255,255,255,0.10)"
                                    strokeWidth={1}
                                />
                            </svg>

                            {/* Center bubble */}
                            <div className="pointer-events-none absolute inset-[27.5%] grid place-items-center rounded-full border border-white/[0.09] bg-[radial-gradient(circle_at_top,rgba(255,255,255,0.09),transparent_55%),linear-gradient(180deg,rgba(15,23,42,0.98),rgba(9,14,27,0.98))] text-center shadow-[inset_0_0_0_10px_rgba(255,255,255,0.025),0_18px_42px_rgba(0,0,0,0.34)]">
                                <AnimatePresence mode="wait" initial={false}>
                                    <motion.div
                                        key={activeRow?.key ?? 'total'}
                                        initial={reduce ? false : { opacity: 0, y: 6 }}
                                        animate={{ opacity: 1, y: 0 }}
                                        exit={reduce ? { opacity: 1, y: 0 } : { opacity: 0, y: -6 }}
                                        transition={
                                            reduce
                                                ? { duration: 0 }
                                                : { duration: 0.2, ease: [0.16, 1, 0.3, 1] }
                                        }
                                        className="px-1"
                                    >
                                        <p className="mb-1 text-[10px] font-black uppercase tracking-widest text-white/60">
                                            {activeRow
                                                ? isIncome
                                                    ? 'Income'
                                                    : activeRow.type
                                                : copy.centerLabel}
                                        </p>
                                        <p className="text-2xl font-black tracking-tight text-white tabular-nums">
                                            {activeRow
                                                ? `${activeRow.pct.toFixed(1)}%`
                                                : formatAmount(total)}
                                        </p>
                                        <p className="mx-auto mt-1 max-w-[104px] text-[10px] font-bold leading-tight text-indigo-200/90">
                                            {activeRow
                                                ? `${sectorLabel(activeRow.sector)} • ${formatAmount(
                                                      activeRow.value,
                                                  )}`
                                                : 'Select a slice or row'}
                                        </p>
                                    </motion.div>
                                </AnimatePresence>
                            </div>
                        </div>

                        <div className="rounded-xl border border-white/[0.06] bg-white/[0.03] px-4 py-3">
                            <p className="text-[10px] font-bold uppercase tracking-widest text-white/60">
                                {copy.concentrationLabel}
                            </p>
                            <p className="mt-1 text-xl font-black tabular-nums text-white">
                                {metrics.topFivePct.toFixed(1)}%
                            </p>
                            <p className="mt-0.5 text-[11px] font-medium text-white/50">
                                {copy.concentrationSuffix} {rows.length} sectors
                            </p>
                        </div>
                    </div>

                    {/* ── Right: table is the accessible legend ── */}
                    <div className="min-w-0">
                        <table
                            className="-mt-1.5 w-full table-fixed border-separate border-spacing-y-1.5"
                            aria-label={isIncome ? 'Forward income by sector' : 'Allocation by sector and asset class'}
                        >
                            <caption className="sr-only">{copy.caption}</caption>
                            <thead>
                                <tr className="text-left text-[10px] font-bold uppercase tracking-widest text-white/60">
                                    <th className="pb-2 pr-2 sm:pr-3">Sector</th>
                                    <th className="hidden w-16 pb-2 pr-2 text-right sm:table-cell sm:pr-3">
                                        Weight
                                    </th>
                                    <th
                                        className={cn(
                                            'w-24 pb-2 pr-2 text-right sm:pr-3',
                                            !isIncome && 'hidden sm:table-cell',
                                        )}
                                    >
                                        {copy.valueHeader}
                                    </th>
                                    {showReturn && (
                                        <th className="w-[72px] pb-2 text-right">Return</th>
                                    )}
                                </tr>
                            </thead>
                            <tbody>
                                {rows.map((row, i) => {
                                    const active = sliceActive(row.key);
                                    const ret = sectorReturn(row);
                                    const showType =
                                        mixedTypes &&
                                        (row.typeKey !== dominantTypeKey ||
                                            duplicateSectors.has(sectorLabel(row.sector)));
                                    return (
                                        <motion.tr
                                            key={row.key}
                                            tabIndex={0}
                                            initial={reduce ? false : { opacity: 0, y: 8 }}
                                            animate={{ opacity: 1, y: 0 }}
                                            transition={{
                                                delay: reduce ? 0 : i * 0.03 + 0.12,
                                                duration: 0.25,
                                                ease: [0.16, 1, 0.3, 1],
                                            }}
                                            className={cn(
                                                'cursor-pointer outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-indigo-400/60',
                                                active && '[&_td]:bg-white/[0.08]'
                                            )}
                                            onMouseEnter={() => setHoverKey(row.key)}
                                            onMouseLeave={clearHover}
                                            onFocus={() => setHoverKey(row.key)}
                                            onBlur={clearHover}
                                            onClick={() => toggleSelect(row.key)}
                                            onKeyDown={(event) => {
                                                if (event.key === 'Enter' || event.key === ' ') {
                                                    event.preventDefault();
                                                    toggleSelect(row.key);
                                                }
                                            }}
                                        >
                                            <td className="rounded-l-xl border-y border-l border-white/[0.06] bg-white/[0.03] px-2 py-2.5 transition-colors sm:px-3">
                                                <div className="flex items-center gap-2.5">
                                                    <span
                                                        className="allocation-swatch shrink-0"
                                                        data-swatch={
                                                            row.unclassified
                                                                ? 'unclassified'
                                                                : row.colorIndex
                                                        }
                                                        aria-hidden="true"
                                                    />
                                                    <div className="flex min-w-0 items-center gap-2">
                                                        <p className="truncate text-[11px] font-bold leading-tight text-white sm:text-[13px]">
                                                            {sectorLabel(row.sector)}
                                                            {showType && (
                                                                <span className="sm:hidden">
                                                                    {' '}
                                                                    ({row.type})
                                                                </span>
                                                            )}
                                                        </p>
                                                        {showType && (
                                                            <span className="hidden shrink-0 rounded-full border border-white/10 bg-white/[0.06] px-1.5 py-px text-[10px] font-bold uppercase tracking-wider text-white/50 sm:inline-flex">
                                                                {row.type}
                                                            </span>
                                                        )}
                                                    </div>
                                                </div>
                                            </td>
                                            <td className="hidden w-16 border-y border-white/[0.06] bg-white/[0.03] px-2 py-2.5 text-right text-xs font-bold text-white tabular-nums transition-colors sm:table-cell sm:px-3">
                                                {row.pct.toFixed(1)}%
                                            </td>
                                            <td
                                                className={cn(
                                                    'w-24 border-y border-white/[0.06] bg-white/[0.03] px-2 py-2.5 text-right text-xs font-bold text-white/80 tabular-nums transition-colors sm:px-3',
                                                    isIncome
                                                        ? 'rounded-r-xl border-r'
                                                        : 'hidden sm:table-cell',
                                                )}
                                            >
                                                {formatAmount(row.value)}
                                            </td>
                                            {showReturn && (
                                                <td
                                                    title={`Unrealized gain/loss ${formatAmount(
                                                        row.gain_loss,
                                                        { minimumFractionDigits: 2, maximumFractionDigits: 2 },
                                                    )}`}
                                                    className={cn(
                                                        'w-[72px] rounded-r-xl border-y border-r border-white/[0.06] bg-white/[0.03] px-2 py-2.5 text-right text-xs font-bold tabular-nums transition-colors sm:px-3',
                                                        ret == null
                                                            ? 'text-white/50'
                                                            : ret >= 0
                                                              ? 'text-financial-up'
                                                              : 'text-financial-down',
                                                    )}
                                                >
                                                    {ret == null
                                                        ? '—'
                                                        : `${ret >= 0 ? '+' : ''}${ret.toFixed(1)}%`}
                                                </td>
                                            )}
                                        </motion.tr>
                                    );
                                })}
                            </tbody>
                        </table>
                    </div>
                </div>
            </div>
        </div>
    );
}
