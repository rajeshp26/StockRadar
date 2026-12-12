import { beforeEach, describe, expect, it, vi } from 'vitest';
import { renderHook } from '@testing-library/react';

const { mockAuth } = vi.hoisted(() => ({ mockAuth: vi.fn() }));

vi.mock('@/providers/auth-context', () => ({
    useOptionalAuth: () => mockAuth(),
}));

import {
    useCurrencyFormatter,
    usePreferredCurrency,
} from '@/features/portfolio/hooks/use-currency-formatter';

function expected(value: number, currency: string): string {
    return value.toLocaleString(undefined, {
        style: 'currency',
        currency,
        minimumFractionDigits: 2,
    });
}

describe('dividend currency formatter (WEB-015)', () => {
    beforeEach(() => {
        mockAuth.mockReset();
    });

    it('falls back to USD when no user is present', () => {
        mockAuth.mockReturnValue(undefined);

        const { result } = renderHook(() => usePreferredCurrency());
        const { result: fmt } = renderHook(() => useCurrencyFormatter());

        expect(result.current).toBe('USD');
        expect(fmt.current(1234.5)).toBe(expected(1234.5, 'USD'));
    });

    it('uses the user preferred currency for dividend amounts', () => {
        mockAuth.mockReturnValue({ user: { preferred_currency: 'cad' } });

        const { result } = renderHook(() => usePreferredCurrency());
        const { result: fmt } = renderHook(() => useCurrencyFormatter());

        expect(result.current).toBe('CAD');
        expect(fmt.current(1234.5)).toBe(expected(1234.5, 'CAD'));
        expect(fmt.current(1234.5)).not.toBe(expected(1234.5, 'USD'));
    });

    it('supports a non-USD, non-symbol-overlapping currency', () => {
        mockAuth.mockReturnValue({ user: { preferred_currency: 'INR' } });

        const { result: fmt } = renderHook(() => useCurrencyFormatter());
        expect(fmt.current(99.25)).toBe(expected(99.25, 'INR'));
    });

    it('ignores malformed currency codes instead of throwing', () => {
        mockAuth.mockReturnValue({ user: { preferred_currency: 'bad currency!' } });

        const { result } = renderHook(() => usePreferredCurrency());
        const { result: fmt } = renderHook(() => useCurrencyFormatter());

        expect(result.current).toBe('USD');
        expect(() => fmt.current(10)).not.toThrow();
        expect(fmt.current(10)).toBe(expected(10, 'USD'));
    });

    it('renders missing values as an em dash', () => {
        mockAuth.mockReturnValue(undefined);

        const { result: fmt } = renderHook(() => useCurrencyFormatter());
        expect(fmt.current(null)).toBe('—');
        expect(fmt.current(undefined)).toBe('—');
    });
});
