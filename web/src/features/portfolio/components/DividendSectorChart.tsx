'use client';

import { useMemo } from 'react';
import { AllocationOverviewCard } from './AllocationOverviewCard';
import type { AllocationSegment, TypeAllocationSegment } from '../types/portfolio.types';

interface SectorDataPoint {
    sector: string;
    value: number;
    /** Number of dividend-paying holdings in the sector. */
    count?: number;
}

interface DividendSectorChartProps {
    data: SectorDataPoint[];
    isLoading?: boolean;
    currency?: string;
    mixed?: boolean;
}

export function DividendSectorChart({
    data,
    isLoading,
    currency = 'USD',
    mixed = false,
}: DividendSectorChartProps) {
    const { segments, totalValue } = useMemo(() => {
        if (!data || data.length === 0) {
            return { segments: [], totalValue: 0 };
        }
        const total = data.reduce((sum, d) => sum + (d.value || 0), 0);
        const segments: AllocationSegment[] = data.map((d) => ({
            segment: d.sector,
            value: d.value,
            weight: total > 0 ? (d.value / total) * 100 : 0,
            count: d.count ?? 0,
            gain_loss: 0,
        }));
        return { segments, totalValue: total };
    }, [data]);

    if (isLoading) {
        return (
            <div className="panel-solid p-6 relative overflow-hidden">
                <p className="mb-1 text-[10px] font-black uppercase tracking-widest text-white/60">
                    Income by sector
                </p>
                <div className="mb-4 h-4 w-48 rounded bg-white/5 glass-shimmer" />
                <div className="h-[300px] rounded-xl bg-white/[0.02] glass-shimmer" />
            </div>
        );
    }

    if (!segments || segments.length === 0) {
        return (
            <div className="panel-solid p-6 relative overflow-hidden">
                <p className="mb-1 text-[10px] font-black uppercase tracking-widest text-white/60">
                    Income by sector
                </p>
                <h3 className="mb-4 text-lg font-black tracking-tight text-white">
                    Forward Income by Sector
                </h3>
                <div className="flex h-[250px] items-center justify-center">
                    <p className="text-sm italic text-white/60">No dividend income by sector yet.</p>
                </div>
            </div>
        );
    }

    const types: TypeAllocationSegment[] = [];

    return (
        <AllocationOverviewCard
            types={types}
            segments={segments}
            totalValue={totalValue}
            currency={currency}
            mixedCurrency={mixed}
            mode="income"
        />
    );
}
