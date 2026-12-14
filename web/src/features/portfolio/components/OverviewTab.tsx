"use client";

import { TrendingUp, TrendingDown, DollarSign, Wallet, Banknote, BarChart3 } from "lucide-react";
import type { LucideIcon } from "lucide-react";
import { Skeleton } from "@/components/ui/skeleton";
import { Button } from "@/components/ui/button";
import { usePortfolioOverview, usePortfolioAllocation } from "../hooks/usePortfolio";
import { LazyPerformanceChart } from "./LazyPerformanceChart";
import { AllocationOverviewCard } from "./AllocationOverviewCard";
import { formatCurrency } from "@/lib/currency";
import type { AllocationSegment, TypeAllocationSegment } from "../types/portfolio.types";

interface OverviewTabProps {
  accountIds?: number[];
}

function formatSignedCurrency(
  value: number | null | undefined,
  currency?: string | null,
): string {
  if (value == null) return "—";
  const text = formatCurrency(Math.abs(value), currency);
  return value >= 0 ? `+${text}` : `-${text}`;
}

function formatSignedPct(value: number | null | undefined): string {
  if (value == null) return "—";
  return `${value >= 0 ? "+" : ""}${value.toFixed(2)}%`;
}

interface KpiCard {
  label: string;
  value: string;
  subValue?: string;
  icon: LucideIcon;
  valueClass: string;
  subValueClass?: string;
}

function renderKpiCard(card: KpiCard) {
  const Icon = card.icon;
  return (
    <div key={card.label} className="panel-solid p-4">
      <div className="flex items-center justify-between mb-2">
        <p className="glass-overline">{card.label}</p>
        <span className="p-1.5 rounded-lg bg-white/[0.03]" aria-hidden="true">
          <Icon className="h-3.5 w-3.5 text-white/40" />
        </span>
      </div>
      <p className={`text-xl font-black tabular-nums ${card.valueClass}`}>{card.value}</p>
      {card.subValue != null && (
        <p className={`mt-1 text-xs font-bold ${card.subValueClass ?? "text-white/60"}`}>
          {card.subValue}
        </p>
      )}
    </div>
  );
}

export function OverviewTab({ accountIds }: OverviewTabProps) {
  const overviewIds = accountIds?.length === 1 ? accountIds : undefined;
  const {
    data: overview,
    isLoading: overviewLoading,
    isError,
    refetch,
  } = usePortfolioOverview(overviewIds);
  const { data: allocation, isLoading: allocationLoading } = usePortfolioAllocation(
    "sector",
    accountIds
  );

  const segments: AllocationSegment[] = allocation?.segments ?? [];
  const types: TypeAllocationSegment[] = allocation?.types ?? [];
  const hasAllocationData = segments.length > 0 || types.length > 0;

  if (overviewLoading) {
    return (
      <div className="space-y-6">
        <Skeleton className="h-[128px] rounded-lg" />
        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
          {Array.from({ length: 4 }).map((_, i) => (
            <Skeleton key={i} className="h-24 rounded-lg" />
          ))}
        </div>
        <Skeleton className="h-[320px] rounded-2xl" />
      </div>
    );
  }

  if (isError && !overview) {
    return (
      <div className="panel-solid p-8 text-center">
        <p className="text-sm text-white/70">We couldn't load your portfolio.</p>
        <Button
          variant="outline"
          className="glass-button-secondary mt-4"
          onClick={() => refetch()}
        >
          Try again
        </Button>
      </div>
    );
  }

  if (
    !overview ||
    (typeof overview.total_value !== "number" && typeof overview.net_worth !== "number")
  ) {
    return (
      <div className="panel-solid p-8 text-center">
        <p className="text-sm text-white/70">
          No portfolio data yet. Add a trade or import a CSV to get started.
        </p>
      </div>
    );
  }

  const ccy = overview.value_currency;
  const totalValue = overview.total_value ?? overview.net_worth;
  const cashBalance = overview.cash_balance ?? 0;
  const invested = overview.total_cost_basis ?? 0;
  const lifeDividends = overview.total_dividends ?? overview.ytd_dividends ?? 0;
  const gainPositive = (overview.total_gain_loss ?? 0) >= 0;
  const pctPositive = (overview.total_gain_loss_pct ?? 0) >= 0;

  const cards: KpiCard[] = [
    {
      label: "Amount Invested",
      value: formatCurrency(invested, ccy),
      subValue: `Cost basis · ${overview.accounts_count ?? 0} ${(overview.accounts_count ?? 0) === 1 ? "account" : "accounts"}`,
      icon: BarChart3,
      valueClass: "text-white",
      subValueClass: "text-white/60",
    },
    {
      label: "Amount in Cash",
      value: formatCurrency(cashBalance, ccy),
      icon: Wallet,
      valueClass: "text-white",
    },
    {
      label: "Total Dividends",
      value: formatCurrency(lifeDividends, ccy),
      subValue: "Lifetime",
      icon: Banknote,
      valueClass: "text-white",
      subValueClass: "text-white/60",
    },
    {
      label: "Total Gain/Loss",
      value: formatSignedCurrency(overview.total_gain_loss, ccy),
      subValue: `${formatSignedPct(overview.total_gain_loss_pct)} on holdings`,
      icon: gainPositive ? TrendingUp : TrendingDown,
      valueClass:
        overview.total_gain_loss == null
          ? "text-white/60"
          : gainPositive
            ? "text-financial-up"
            : "text-financial-down",
      subValueClass:
        overview.total_gain_loss_pct == null
          ? "text-white/60"
          : pctPositive
            ? "text-financial-up-muted"
            : "text-financial-down-muted",
    },
  ];

  return (
    <div className="space-y-6">
      <div className="glass-panel rounded-lg p-5">
        <div className="flex items-center justify-between mb-2">
          <p className="text-[10px] font-black uppercase tracking-widest text-white/60">
            Portfolio Value
          </p>
          <span className="p-2 rounded-lg bg-white/[0.03]" aria-hidden="true">
            <DollarSign className="h-4 w-4 text-white/40" />
          </span>
        </div>
        <p className="text-3xl font-black tabular-nums text-white">
          {formatCurrency(totalValue, ccy)}
        </p>
        <p className="mt-1 text-xs font-bold text-white/60">
          Holdings {formatCurrency(Math.max((totalValue ?? 0) - cashBalance, 0), ccy)} + cash{" "}
          {formatCurrency(cashBalance, ccy)} · {overview.accounts_count ?? 0} account
          {(overview.accounts_count ?? 0) === 1 ? "" : "s"} · {ccy}
        </p>
      </div>

      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
        {cards.map(renderKpiCard)}
      </div>

      {/* Performance */}
      <LazyPerformanceChart accountIds={accountIds} currency={ccy} />

      {/* Allocation */}
      {allocationLoading ? (
        <Skeleton className="h-[320px] rounded-2xl" />
      ) : !hasAllocationData ? (
        <div className="panel-solid p-8 text-center">
          <p className="text-sm text-white/60">
            No sector allocation yet — add holdings to see the breakdown.
          </p>
        </div>
      ) : (
        <AllocationOverviewCard
          types={types}
          segments={segments}
          totalValue={allocation?.total_value ?? 0}
          currency={ccy}
        />
      )}

      {/* Account Breakdown */}
      {overview.account_breakdown.length > 0 && (
        <div className="panel-solid space-y-4 p-6">
          <div className="flex items-center justify-between gap-3">
            <h2 className="text-lg font-black tracking-tight text-white">
              Account Breakdown
            </h2>
            <span className="text-[10px] font-bold uppercase tracking-widest text-white/50">
              By value
            </span>
          </div>
          <div className="space-y-3">
            {[...overview.account_breakdown]
              .sort((a, b) => (b.total_value ?? 0) - (a.total_value ?? 0))
              .map((acct) => (
                <div
                  key={acct.account_id}
                  className="grid grid-cols-[minmax(0,1fr)_120px] items-center gap-x-3 gap-y-1 rounded-lg px-3 py-2 sm:grid-cols-[minmax(0,1fr)_170px_130px]"
                >
                  <div className="col-span-2 min-w-0 sm:col-span-1">
                  <p className="text-sm font-bold text-white truncate">{acct.account_name}</p>
                  {acct.account_type && (
                    <p className="text-[10px] text-white/50">
                      {acct.account_type}
                      {acct.brokerage_name ? ` · ${acct.brokerage_name}` : ""}
                    </p>
                  )}
                </div>
                <div className="min-w-0 text-left sm:text-right">
                  <p className="text-sm tabular-nums text-white/90">
                    {formatCurrency(acct.total_value, acct.value_currency || ccy)}
                  </p>
                  <p className="text-[10px] text-white/50">{acct.holdings_count} positions</p>
                  {acct.cash_balance != null && (
                    <p className="text-[10px] text-white/50">
                      Cash {formatCurrency(acct.cash_balance, acct.value_currency || ccy)}
                    </p>
                  )}
                </div>
                <div className="text-right shrink-0">
                  <p
                    className={`tabular-nums ${
                      acct.gain_loss >= 0 ? "text-financial-up" : "text-financial-down"
                    }`}
                  >
                    {formatSignedCurrency(acct.gain_loss, acct.value_currency || ccy)}
                  </p>
                  <p
                    className={`text-[10px] tabular-nums ${
                      acct.gain_loss_pct >= 0
                        ? "text-financial-up-muted"
                        : "text-financial-down-muted"
                    }`}
                  >
                    {formatSignedPct(acct.gain_loss_pct)}
                  </p>
                </div>
              </div>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}
