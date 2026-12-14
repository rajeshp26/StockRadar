'use client';

import { useCallback } from 'react';
import { formatCurrency, getCurrencySymbol } from '@/lib/currency';
import { usePreferredCurrency } from './use-currency-formatter';

const CURRENCY_CODE = /^[A-Za-z]{3}$/;

export interface DividendAmountOptions {
  minimumFractionDigits?: number;
  maximumFractionDigits?: number;
}

export interface DividendCurrencyState {
  /** Reporting currency code used for single-currency totals. */
  currency: string;
  /** True when the backend mixed CAD/USD amounts without FX conversion. */
  mixed: boolean;
  /** Formats an amount, prefixing ≈ when the totals are mixed. */
  format: (value: number | null | undefined, options?: DividendAmountOptions) => string;
  /** Compact axis label, e.g. C$1,200 or ≈1,200. */
  compact: (value: number) => string;
}

/**
 * Dividend totals can span account currencies. The backend reports
 * `currency: "Mixed"` and `currencies_mixed: true` in that case; labelling a
 * mixed CAD/USD sum with a single "$" is incorrect, so amounts are rendered as
 * approximate numbers with no currency symbol until FX conversion exists.
 */
export function useDividendCurrency(summary?: {
  currency?: string | null;
  currencies_mixed?: boolean;
} | null): DividendCurrencyState {
  const preferred = usePreferredCurrency();
  const mixed = summary?.currencies_mixed ?? false;
  const raw = summary?.currency ?? null;
  const currency =
    raw && raw !== 'Mixed' && CURRENCY_CODE.test(raw) ? raw.toUpperCase() : preferred;

  const format = useCallback(
    (value: number | null | undefined, options?: DividendAmountOptions) => {
      if (value == null) return '—';
      const min = options?.minimumFractionDigits ?? 2;
      const max = options?.maximumFractionDigits ?? 2;
      if (mixed) {
        return `≈ ${value.toLocaleString(undefined, {
          minimumFractionDigits: min,
          maximumFractionDigits: max,
        })}`;
      }
      return formatCurrency(value, currency, {
        minimumFractionDigits: min,
        maximumFractionDigits: max,
      });
    },
    [currency, mixed],
  );

  const compact = useCallback(
    (value: number) => {
      const formatted = value.toLocaleString(undefined, { maximumFractionDigits: 0 });
      return mixed ? `≈${formatted}` : `${getCurrencySymbol(currency)}${formatted}`;
    },
    [currency, mixed],
  );

  return { currency, mixed, format, compact };
}
