'use client';

import { useCallback } from 'react';
import { useOptionalAuth } from '@/providers/auth-context';

const CURRENCY_CODE = /^[A-Za-z]{3}$/;

/**
 * WEB-015: one shared formatter for all dividend views, driven by the user's
 * preferred_currency setting instead of a hardcoded USD.
 *
 * Falls back to USD when no authenticated user is present (story/test renders)
 * or when the stored value is not a valid ISO-4217-shaped code, so
 * `toLocaleString` can never throw on corrupted profile data.
 */
export function usePreferredCurrency(): string {
    const auth = useOptionalAuth();
    const configured = auth?.user?.preferred_currency;
    return CURRENCY_CODE.test(configured ?? '') ? configured!.toUpperCase() : 'USD';
}

export function useCurrencyFormatter(): (value: number | null | undefined) => string {
    const currency = usePreferredCurrency();
    return useCallback(
        (value: number | null | undefined) =>
            value == null
                ? '—'
                : value.toLocaleString(undefined, {
                    style: 'currency',
                    currency,
                    minimumFractionDigits: 2,
                }),
        [currency],
    );
}
