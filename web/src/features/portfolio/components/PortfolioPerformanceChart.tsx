"use client";

import { useEffect, useState } from "react";
import { useReducedMotion } from "motion/react";
import {
  Area,
  Bar,
  Cell,
  XAxis,
  YAxis,
  Tooltip,
  CartesianGrid,
  ResponsiveContainer,
  Line,
  ComposedChart,
  Legend,
} from "recharts";
import { Button } from "@/components/ui/button";
import { formatCurrency } from "@/lib/currency";
import { usePortfolioPerformance, useBenchmarks, useBenchmarkCompare } from "../hooks/usePortfolio";
import { TimePeriodSelector } from "./TimePeriodSelector";
import { ChartVariantToggle, type ChartVariant } from "./ChartVariantToggle";
import { BenchmarkSelector } from "@/components/ui/benchmark-selector";
import type { TimePeriod, BenchmarkCompareResponse } from "../types/portfolio.types";
import { getDateAxis, formatAxisTick } from "@/lib/chart-time-axis";
import { formatAxisNumber } from "@/lib/compact-number";
import { useChartWidth } from "@/lib/use-chart-width";

const BENCHMARK_LINE_COLORS = ["#22d3ee", "#a78bfa", "#f472b6", "#60a5fa", "#e879f9"];
const NET_DEPOSITS_COLOR = "#94a3b8";

function formatTooltipDate(value: string): string {
  const date = new Date(value.includes("T") ? value : `${value}T00:00:00`);
  if (Number.isNaN(date.getTime())) return value;
  return date.toLocaleDateString(undefined, {
    month: "short",
    day: "numeric",
    year: "numeric",
  });
}

// Benchmark values are simulated in the same currency as the portfolio ("what
// the same deposits would be worth"), so both series stay on one dollar axis.
// No normalisation: switching the axis to percent would hide the deposits and
// break the backend's direct-comparison contract.

export function PortfolioPerformanceChart({
  accountIds,
  currency,
}: {
  accountIds?: number[];
  currency?: string | null;
}) {
  const reduceMotion = useReducedMotion();
  const [period, setPeriod] = useState<TimePeriod>("1Y");
  const [chartVariant, setChartVariant] = useState<ChartVariant>("trend");
  const [selectedBenchmarks, setSelectedBenchmarks] = useState<string[]>([]);
  const [selectedIndex, setSelectedIndex] = useState<number | null>(null);
  const { ref: widthRef, width: chartWidth } = useChartWidth();

  const {
    data: perf,
    isLoading: perfLoading,
    isError: perfError,
    isFetching,
  } = usePortfolioPerformance(period, accountIds);
  const { data: benchmarks } = useBenchmarks();
  const {
    data: compareData,
    isLoading: compareLoading,
    isError: compareError,
  } = useBenchmarkCompare(period, selectedBenchmarks, accountIds);

  const chartDataRaw = buildChartData(perf?.snapshots, compareData, selectedBenchmarks);
  // Defense in depth: enforce window-authoritative axis. Even if the API regresses,
  // the chart must not stretch to dates outside the portfolio's loaded window.
  const portfolioDates = (perf?.snapshots || []).map((s) => s.date).sort();
  const windowStart = portfolioDates[0];
  const windowEnd = portfolioDates[portfolioDates.length - 1];
  const windowedData = windowStart && windowEnd
    ? chartDataRaw.filter((d) => {
        const ds = String(d.date);
        return ds >= windowStart && ds <= windowEnd;
      })
    : chartDataRaw;
  // A benchmark whose series is flat or single-point has no usable history; plotting
  // it would read as a real zero return. Hide it and say so instead.
  const usableBenchmarks = selectedBenchmarks.filter((symbol) => {
    const series = compareData?.benchmarks?.find((b) => b.symbol === symbol)?.data ?? [];
    const values = series.map((point) => Number(point.value)).filter(Number.isFinite);
    return values.length > 1 && new Set(values).size > 1;
  });
  const unusableBenchmarks = selectedBenchmarks.filter(
    (symbol) => !usableBenchmarks.includes(symbol),
  );
  const showBenchmarks = usableBenchmarks.length > 0;
  const chartData = windowedData;
  const dateAxis = getDateAxis(
    period,
    chartData.map((d) => String(d.date)),
    { widthPx: chartWidth }
  );
  const hasData =
    chartData.length > 1 &&
    chartData.some((d) => {
      const portfolio = d.portfolio;
      return typeof portfolio === "number" && portfolio > 0;
    });
  const selectedRow = selectedIndex != null ? chartData[selectedIndex] : null;

  useEffect(() => {
    setSelectedIndex(null);
  }, [period, chartVariant, selectedBenchmarks]);

  if (perfError) {
    return (
      <div className="panel-solid p-6">
        <div className="flex items-center justify-between mb-4">
          <div className="flex items-baseline gap-2">
            <h2 className="text-lg font-black tracking-tight text-white">
              Portfolio Performance
            </h2>
            <span className="hidden text-[10px] font-bold uppercase tracking-widest text-white/50 sm:inline">
              End of Day
            </span>
            {currency && (
              <span className="text-[10px] font-bold uppercase tracking-widest text-white/50">
                {currency}
              </span>
            )}
          </div>
        </div>
        <div className="h-[300px] md:h-[400px] flex items-center justify-center">
          <p className="text-white/60 text-sm">Unable to load performance data</p>
        </div>
      </div>
    );
  }

  if (perfLoading) {
    return (
      <div className="panel-solid p-6">
        <div className="flex items-center justify-between mb-4">
          <div className="h-5 w-32 rounded bg-white/5 animate-pulse motion-reduce:animate-none" />
          <div className="h-8 w-64 rounded-full bg-white/5 animate-pulse motion-reduce:animate-none" />
        </div>
        <div className="h-[300px] rounded-xl bg-white/[0.02]" />
      </div>
    );
  }

  return (
    <div className="panel-solid overflow-visible p-6">
      <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
        <div className="flex w-full items-baseline gap-2 sm:w-auto">
          <h2 className="text-lg font-black tracking-tight text-white">
            Portfolio Performance
          </h2>
          <span className="hidden text-[10px] font-bold uppercase tracking-widest text-white/50 sm:inline">
            End of Day
          </span>
          <span className="text-[10px] font-bold uppercase tracking-widest text-white/50">
            {currency}
          </span>
        </div>
        <div className="flex w-full flex-wrap items-center gap-2 sm:w-auto sm:gap-3">
          <ChartVariantToggle value={chartVariant} onChange={setChartVariant} />
          <BenchmarkSelector
            benchmarks={benchmarks || []}
            selected={selectedBenchmarks}
            onToggle={(symbol) =>
              setSelectedBenchmarks((prev) =>
                prev.includes(symbol) ? prev.filter((s) => s !== symbol) : [...prev, symbol]
              )
            }
          />
          <div className="no-scrollbar max-w-full overflow-x-auto">
            <TimePeriodSelector value={period} onChange={setPeriod} />
          </div>
        </div>
      </div>

      {isFetching && !perfLoading && (
        <div className="h-0.5 rounded-full bg-indigo-500/30 overflow-hidden mb-2">
          <div className="h-full w-1/3 bg-indigo-400 rounded-full animate-pulse" />
        </div>
      )}
      {perf?.spike_detected && (
        <div className="mb-3 px-3 py-2 rounded-lg bg-amber-500/10 border border-amber-500/20">
          <p className="text-xs text-amber-400/80">
            Data quality notice: One or more data points may reflect pricing inconsistencies and
            could be corrected as newer data becomes available.
          </p>
        </div>
      )}
      {perf?.data_quality_flag && perf.data_quality_flag !== "OK" && !perf.spike_detected && (
        <div className="mb-3 px-3 py-2 rounded-lg bg-white/[0.03] border border-white/[0.06]">
          <p className="text-xs text-white/60">
            Data quality: {perf.data_quality_flag.replace(/_/g, " ").toLowerCase()}
          </p>
        </div>
      )}
      {showBenchmarks && compareLoading && (
        <div className="mb-2 text-xs text-white/60 italic">Loading benchmark data...</div>
      )}
      {showBenchmarks && compareError && (
        <div className="mb-2 text-xs text-financial-down">Failed to load benchmark data</div>
      )}
      {unusableBenchmarks.length > 0 && !compareLoading && !compareError && (
        <div className="mb-2 rounded-lg border border-amber-500/20 bg-amber-500/[0.06] px-3 py-2 text-xs text-amber-300/80">
          Benchmark history is unavailable for {unusableBenchmarks.join(', ')} in this period; the
          line is hidden.
        </div>
      )}
      <div ref={widthRef} className="h-[300px] md:h-[400px]">
        {hasData ? (
          <ResponsiveContainer width="100%" height="100%">
            <ComposedChart data={chartData}>
              <CartesianGrid strokeDasharray="3 3" stroke="rgba(255,255,255,0.06)" />
              <XAxis
                dataKey="date"
                tick={{ fill: "rgba(255,255,255,0.5)", fontSize: 11 }}
                axisLine={false}
                tickLine={false}
                ticks={dateAxis.ticks}
                tickFormatter={(val: string) => formatAxisTick(val, dateAxis.tickFormat)}
              />
              <YAxis
                tick={{ fill: "rgba(255,255,255,0.5)", fontSize: 11 }}
                axisLine={false}
                tickLine={false}
                tickFormatter={(val: number) => formatAxisNumber(val)}
              />
              <Tooltip
                contentStyle={{
                  background: "rgba(12,15,28,0.96)",
                  border: "1px solid rgba(255,255,255,0.1)",
                  borderRadius: "12px",
                  boxShadow: "0 12px 32px rgba(0,0,0,0.45)",
                }}
                labelStyle={{ color: "rgba(255,255,255,0.7)", fontSize: 12 }}
                itemStyle={{ fontSize: 13 }}
                cursor={{
                  stroke: "rgba(129,140,248,0.55)",
                  strokeWidth: 1,
                  strokeDasharray: "4 4",
                }}
                labelFormatter={(label) => formatTooltipDate(String(label))}
                formatter={(value, name) => {
                  const numeric = Number(value);
                  if (name === "Portfolio Value" || name === "Net Deposits") {
                    return [formatCurrency(numeric, currency), String(name)];
                  }
                  if (showBenchmarks && usableBenchmarks.includes(String(name))) {
                    return [formatCurrency(numeric, currency), String(name)];
                  }
                  return [numeric.toLocaleString(undefined, { maximumFractionDigits: 2 }), String(name)];
                }}
              />
              {chartVariant === "trend" && (
                <Area
                  key="area-portfolio"
                  type="monotone"
                  dataKey="portfolio"
                  stroke="#818cf8"
                  fill="#818cf8"
                  fillOpacity={0.15}
                  strokeWidth={2}
                  name="Portfolio Value"
                  dot={false}
                  isAnimationActive={!reduceMotion}
                  animationDuration={450}
                />
              )}
              {chartVariant === "trend" && (
                <Line
                  key="line-netDeposits"
                  type="monotone"
                  dataKey="netDeposits"
                  stroke={NET_DEPOSITS_COLOR}
                  strokeWidth={2}
                  strokeDasharray="6 3"
                  name="Net Deposits"
                  dot={false}
                  isAnimationActive={!reduceMotion}
                  animationDuration={450}
                />
              )}
              {chartVariant === "bar" && (
                <Bar
                  key="bar-portfolio"
                  dataKey="portfolio"
                  fill="#818cf8"
                  fillOpacity={0.9}
                  radius={[4, 4, 0, 0]}
                  maxBarSize={32}
                  name="Portfolio Value"
                  cursor="pointer"
                  activeBar={{ fill: "#c7d2fe" }}
                  onClick={(_data, index) => setSelectedIndex(index)}
                  isAnimationActive={!reduceMotion}
                  animationDuration={450}
                >
                  {chartData.map((row, index) => (
                    <Cell
                      key={String(row.date)}
                      fill={selectedIndex === index ? "#a5b4fc" : "#818cf8"}
                    />
                  ))}
                </Bar>
              )}
              {chartVariant === "bar" && (
                <Bar
                  key="bar-netDeposits"
                  dataKey="netDeposits"
                  fill={NET_DEPOSITS_COLOR}
                  fillOpacity={0.85}
                  radius={[4, 4, 0, 0]}
                  maxBarSize={32}
                  name="Net Deposits"
                  cursor="pointer"
                  activeBar={{ fill: "#cbd5e1" }}
                  onClick={(_data, index) => setSelectedIndex(index)}
                  isAnimationActive={!reduceMotion}
                  animationDuration={450}
                >
                  {chartData.map((row, index) => (
                    <Cell
                      key={String(row.date)}
                      fill={selectedIndex === index ? "#cbd5e1" : NET_DEPOSITS_COLOR}
                    />
                  ))}
                </Bar>
              )}
              {usableBenchmarks.map((sym, i) => (
                <Line
                  key={sym}
                  type="monotone"
                  dataKey={sym}
                  stroke={BENCHMARK_LINE_COLORS[i % BENCHMARK_LINE_COLORS.length]}
                  strokeWidth={2}
                  strokeDasharray="2 3"
                  name={sym}
                  dot={false}
                  isAnimationActive={!reduceMotion}
                  animationDuration={450}
                />
              ))}
              <Legend
                wrapperStyle={{
                  fontSize: 12,
                  color: "rgba(255,255,255,0.5)",
                }}
              />
            </ComposedChart>
          </ResponsiveContainer>
        ) : (
          <div className="flex h-full items-center justify-center">
            <p className="text-white/60 text-sm">
              {!perf?.snapshots
                ? "Unable to load performance data"
                : chartData.length <= 1
                  ? "Need at least 2 data points to render a chart"
                  : "All portfolio values are zero"}
            </p>
          </div>
        )}
      </div>

      {chartVariant === "bar" && selectedRow && (
        <div className="mt-3 flex flex-wrap items-center gap-x-4 gap-y-1 rounded-lg border border-indigo-400/20 bg-indigo-500/[0.06] px-3 py-2 text-xs">
          <span className="font-bold text-white">{formatTooltipDate(String(selectedRow.date))}</span>
          <span className="text-white/70">
            Portfolio{" "}
            {selectedRow.portfolio == null
              ? "—"
              : formatCurrency(Number(selectedRow.portfolio), currency)}
          </span>
          <span className="text-white/70">
            Net deposits{" "}
            {selectedRow.netDeposits == null
              ? "—"
              : formatCurrency(Number(selectedRow.netDeposits), currency)}
          </span>
          {showBenchmarks &&
            usableBenchmarks.map((sym) => (
              <span key={sym} className="text-white/70">
                {sym}{" "}
                {selectedRow[sym] == null
                  ? "—"
                  : formatCurrency(Number(selectedRow[sym]), currency)}
              </span>
            ))}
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
        <caption>Portfolio performance data</caption>
        <thead>
          <tr>
            <th>Date</th>
            <th>Portfolio value</th>
            <th>Net deposits</th>
            {usableBenchmarks.map((sym) => (
              <th key={sym}>{sym}</th>
            ))}
          </tr>
        </thead>
        <tbody>
          {chartData.map((row) => (
            <tr key={String(row.date)}>
              <td>{String(row.date)}</td>
              <td>
                {row.portfolio == null
                  ? "—"
                  : formatCurrency(Number(row.portfolio), currency)}
              </td>
              <td>
                {row.netDeposits == null
                  ? "—"
                  : formatCurrency(Number(row.netDeposits), currency)}
              </td>
              {usableBenchmarks.map((sym) => (
                <td key={sym}>
                  {row[sym] == null
                    ? "—"
                    : formatCurrency(Number(row[sym]), currency)}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function buildChartData(
  snapshots:
    | { date: string; value: number; cost_basis: number; net_deposits: number }[]
    | undefined,
  compareData: BenchmarkCompareResponse | undefined,
  selectedBenchmarks: string[],
): Record<string, unknown>[] {
  if (!snapshots || snapshots.length === 0) return [];

  if (!compareData || selectedBenchmarks.length === 0) {
    return snapshots.map((s) => ({
      date: s.date,
      portfolio: s.value,
      cost_basis: s.cost_basis,
      netDeposits: s.net_deposits,
    }));
  }

  const dateMap: Record<string, Record<string, number>> = {};
  for (const s of snapshots) {
    dateMap[s.date] = {
      ...dateMap[s.date],
      portfolio: s.value,
      cost_basis: s.cost_basis,
      netDeposits: s.net_deposits,
    };
  }
  if (compareData.benchmarks) {
    for (const bs of compareData.benchmarks) {
      for (const point of bs.data) {
        dateMap[point.date] = { ...dateMap[point.date], [bs.symbol]: point.value };
      }
    }
  }

  const sortedDates = Object.keys(dateMap).sort();
  return sortedDates.map((date) => ({
    date,
    ...dateMap[date],
  }));
}
