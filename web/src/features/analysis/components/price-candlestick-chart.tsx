'use client';

// web/src/features/analysis/components/price-candlestick-chart.tsx
//
// Symbol-level candlestick chart for the Analysis → Technical tab.
//
// KLineChart (Apache-2.0) is a canvas library with no React wrapper, so this
// component owns the imperative lifecycle: init on mount, a data loader that
// reads the latest bars from a ref, resetData when React Query delivers a new
// period, ResizeObserver for width changes, and dispose on unmount.
//
// The portfolio comparison chart stays on Recharts: that series is a normalised
// return line for a basket of accounts, not an OHLC series, and it needs the
// benchmark overlay and the accessible table.

import { useEffect, useMemo, useRef, useState } from 'react';
import { dispose, init, type KLineData } from 'klinecharts';
import { ArrowDownRight, ArrowUpRight, CandlestickChart } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { usePriceHistory } from '@/features/portfolio/hooks/usePortfolio';
import { cn } from '@/lib/utils';
import { SectionHeader } from './shared-ui';

type RangeKey = '1M' | '3M' | '6M' | '1Y';

const RANGES: { key: RangeKey; label: string; days: number }[] = [
  { key: '1M', label: '1M', days: 30 },
  { key: '3M', label: '3M', days: 90 },
  { key: '6M', label: '6M', days: 180 },
  { key: '1Y', label: '1Y', days: 365 },
];

// The candle pane hosts the price bars and the MA overlay. VOL gets its own
// pane below the candles (omitting paneId creates one).
const CANDLE_PANE_ID = 'candle_pane';

const CHART_STYLES = {
  grid: {
    horizontal: { show: true, color: 'rgba(255,255,255,0.06)', size: 1, style: 'solid' as const },
    vertical: { show: true, color: 'rgba(255,255,255,0.04)', size: 1, style: 'solid' as const },
  },
  candle: {
    bar: {
      upColor: '#34d399',
      downColor: '#fb7185',
      noChangeColor: 'rgba(255,255,255,0.4)',
      upBorderColor: '#34d399',
      downBorderColor: '#fb7185',
      noChangeBorderColor: 'rgba(255,255,255,0.4)',
      upWickColor: '#34d399',
      downWickColor: '#fb7185',
      noChangeWickColor: 'rgba(255,255,255,0.4)',
    },
    priceMark: {
      last: {
        upColor: '#34d399',
        downColor: '#fb7185',
        noChangeColor: 'rgba(255,255,255,0.4)',
      },
    },
    tooltip: {
      title: { color: 'rgba(255,255,255,0.7)' },
      legend: { color: 'rgba(255,255,255,0.55)' },
    },
  },
  xAxis: {
    axisLine: { color: 'rgba(255,255,255,0.10)' },
    tickLine: { color: 'rgba(255,255,255,0.10)' },
    tickText: { color: 'rgba(255,255,255,0.45)', size: 11 },
  },
  yAxis: {
    axisLine: { color: 'rgba(255,255,255,0.10)' },
    tickLine: { color: 'rgba(255,255,255,0.10)' },
    tickText: { color: 'rgba(255,255,255,0.45)', size: 11 },
  },
  separator: { color: 'rgba(255,255,255,0.08)' },
  crosshair: {
    horizontal: {
      line: { color: 'rgba(129,140,248,0.6)' },
      text: { backgroundColor: '#4f46e5', color: '#ffffff' },
    },
    vertical: {
      line: { color: 'rgba(129,140,248,0.6)' },
      text: { backgroundColor: '#4f46e5', color: '#ffffff' },
    },
  },
};

function toTimestamp(isoDate: string): number {
  // Midnight UTC keeps the daily bucket stable across the viewer's timezone.
  return Date.parse(`${isoDate}T00:00:00Z`);
}

/**
 * A narrow pane cannot host KLineChart's always-on legend: the OHLC block and
 * the MA values cover most of the candles. Below 480px the tooltip follows the
 * crosshair instead, so the price action stays readable until the user touches.
 */
function applyResponsiveStyles(
  chart: NonNullable<ReturnType<typeof init>>,
  width: number
): void {
  const compact = width > 0 && width < 480;
  chart.setStyles({
    candle: {
      tooltip: {
        showRule: compact ? 'follow_cross' : 'always',
        title: { size: compact ? 10 : 12 },
        legend: { size: compact ? 10 : 12 },
      },
    },
    indicator: {
      tooltip: {
        showRule: compact ? 'follow_cross' : 'always',
        title: { size: compact ? 10 : 12 },
        legend: { size: compact ? 10 : 12 },
      },
    },
  });
}

function formatMoney(value: number): string {
  return value.toLocaleString(undefined, {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  });
}

export function PriceCandlestickChart({ symbol }: { symbol: string }) {
  const [range, setRange] = useState<RangeKey>('1Y');
  const days = RANGES.find((r) => r.key === range)?.days ?? 365;

  const { data, isLoading, isError } = usePriceHistory(symbol, days);

  const containerRef = useRef<HTMLDivElement>(null);
  const chartRef = useRef<ReturnType<typeof init>>(null);
  const barsRef = useRef<KLineData[]>([]);

  const bars = useMemo<KLineData[]>(() => {
    const rows = data?.data ?? [];
    const mapped: KLineData[] = [];
    for (const row of rows) {
      const timestamp = toTimestamp(row.date);
      const { open, high, low, close } = row;
      if (
        !Number.isFinite(timestamp) ||
        open === null ||
        high === null ||
        low === null ||
        close === null ||
        ![open, high, low, close].every((v) => Number.isFinite(v)) ||
        high < low
      ) {
        continue;
      }
      mapped.push({
        timestamp,
        open,
        high,
        low,
        close,
        volume: row.volume ?? 0,
      });
    }
    return mapped.sort((a, b) => a.timestamp - b.timestamp);
  }, [data]);

  const latest = bars[bars.length - 1];
  const first = bars[0];
  const periodChangePct =
    latest && first && first.open > 0
      ? ((latest.close - first.open) / first.open) * 100
      : null;
  const isUp = (periodChangePct ?? 0) >= 0;

  // Mount / symbol change: build the chart and its panes once.
  useEffect(() => {
    const el = containerRef.current;
    if (!el) return;

    const chart = init(el, {
      locale: 'en-US',
      timezone: 'UTC',
      styles: CHART_STYLES,
    });
    if (!chart) return;
    chartRef.current = chart;

    chart.setSymbol({ ticker: symbol, pricePrecision: 2, volumePrecision: 0 });
    chart.setPeriod({ type: 'day', span: 1 });
    // Static bars: the loader pulls whatever the latest render put in the ref.
    chart.setDataLoader({
      getBars: ({ callback }) => callback(barsRef.current, false),
    });
    chart.createIndicator({ name: 'MA', paneId: CANDLE_PANE_ID });
    chart.createIndicator({ name: 'VOL' });

    const applyStyles = () => applyResponsiveStyles(chart, el.clientWidth);
    applyStyles();

    const observer = new ResizeObserver(() => {
      chart.resize();
      applyStyles();
    });
    observer.observe(el);

    return () => {
      observer.disconnect();
      dispose(el);
      chartRef.current = null;
    };
  }, [symbol]);

  // New period data (or the first payload) reloads the existing chart.
  useEffect(() => {
    barsRef.current = bars;
    const chart = chartRef.current;
    if (!chart) return;
    chart.resetData();

    // Fit the selected period instead of KLineChart's default bar count.
    // Without this a "1Y" selection opens on roughly the last quarter.
    const width = containerRef.current?.clientWidth ?? 0;
    if (width > 0 && bars.length > 0) {
      const axisGutter = 64;
      const barSpace = Math.max(1, Math.min(12, Math.floor((width - axisGutter) / bars.length)));
      chart.setBarSpace(barSpace);
    }
    chart.scrollToRealTime(0);
  }, [bars]);

  return (
    <section className="glass-panel p-6" aria-label="Price action">
      <div className="mb-4 flex flex-wrap items-start justify-between gap-4">
        <SectionHeader
          title="Price action"
          subtitle={`${symbol} · daily candles, volume, and moving averages`}
        />
        <div className="flex flex-wrap items-center gap-3">
          {latest && (
            <div className="flex items-baseline gap-2">
              <span className="text-2xl font-black tracking-tight text-white">
                {formatMoney(latest.close)}
              </span>
              {periodChangePct !== null && (
                <span
                  className={cn(
                    'inline-flex items-center gap-1 text-xs font-bold',
                    isUp ? 'text-emerald-400' : 'text-rose-400'
                  )}
                >
                  {isUp ? (
                    <ArrowUpRight className="h-3.5 w-3.5" aria-hidden="true" />
                  ) : (
                    <ArrowDownRight className="h-3.5 w-3.5" aria-hidden="true" />
                  )}
                  {isUp ? '+' : ''}
                  {periodChangePct.toFixed(2)}%
                </span>
              )}
            </div>
          )}
          <div className="glass-segmented" role="group" aria-label="Chart period">
            {RANGES.map((option) => (
              <Button
                key={option.key}
                type="button"
                variant="ghost"
                aria-pressed={range === option.key}
                onClick={() => setRange(option.key)}
                className={cn(
                  'glass-segmented-item h-auto rounded-[0.875rem] px-3 py-1.5 text-[0.7rem] font-extrabold uppercase tracking-[0.1em] hover:bg-transparent',
                  range === option.key && 'active'
                )}
              >
                {option.label}
              </Button>
            ))}
          </div>
        </div>
      </div>

      {isError && (
        <div className="flex h-[320px] items-center justify-center sm:h-[420px]">
          <p className="flex items-center gap-2 text-sm text-white/50">
            <CandlestickChart className="h-4 w-4" aria-hidden="true" />
            Unable to load price history for {symbol}.
          </p>
        </div>
      )}

      {!isError && isLoading && (
        <div
          className="h-[320px] w-full animate-pulse rounded-xl bg-white/[0.03] sm:h-[420px]"
          role="status"
          aria-label={`Loading price history for ${symbol}`}
        />
      )}

      {!isError && !isLoading && bars.length === 0 && (
        <div className="flex h-[320px] items-center justify-center sm:h-[420px]">
          <p className="text-sm text-white/50">
            No daily price history is available for {symbol} in this period.
          </p>
        </div>
      )}

      <div
        ref={containerRef}
        role="img"
        aria-label={`${symbol} candlestick chart with volume and moving averages, ${range}`}
        className={cn(
          'h-[320px] w-full sm:h-[420px]',
          (isError || isLoading || bars.length === 0) && 'hidden'
        )}
      />

      {bars.length > 0 && (
        <table className="sr-only">
          <caption>
            {symbol} daily open, high, low, close, and volume for the last {range}.
          </caption>
          <thead>
            <tr>
              <th scope="col">Date</th>
              <th scope="col">Open</th>
              <th scope="col">High</th>
              <th scope="col">Low</th>
              <th scope="col">Close</th>
              <th scope="col">Volume</th>
            </tr>
          </thead>
          <tbody>
            {bars.map((bar) => (
              <tr key={bar.timestamp}>
                <td>{new Date(bar.timestamp).toISOString().slice(0, 10)}</td>
                <td>{formatMoney(bar.open)}</td>
                <td>{formatMoney(bar.high)}</td>
                <td>{formatMoney(bar.low)}</td>
                <td>{formatMoney(bar.close)}</td>
                <td>{bar.volume ?? 0}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </section>
  );
}
