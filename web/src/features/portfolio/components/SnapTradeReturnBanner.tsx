// web/src/features/portfolio/components/SnapTradeReturnBanner.tsx
//
// Landing state for the browser returning from the SnapTrade portal. The
// backend callback is authoritative: it verifies the signed state, maps the
// accounts and enqueues the initial syncs, then redirects here with a small
// set of result parameters. This banner narrates that result and polls the
// enqueued sync runs so the user sees real progress instead of a spinner that
// means nothing.

'use client';

import { useEffect, useMemo, useRef, useState } from 'react';
import { usePathname, useRouter, useSearchParams } from 'next/navigation';
import { useQueryClient } from '@tanstack/react-query';
import { AnimatePresence, motion, useReducedMotion } from 'motion/react';
import {
    AlertCircle,
    CheckCircle2,
    Loader2,
    RefreshCw,
    X,
} from 'lucide-react';
import { Button } from '@/components/ui/button';
import { cn } from '@/lib/utils';
import { QK } from '@/lib/query-keys';
import { ConnectBrokerageButton } from './ConnectBrokerageButton';
import { useSnapTradeRunStatuses } from '../hooks/useSnapTrade';
import {
    describeSyncStage,
    estimateConnectionRemainingSeconds,
    formatDuration,
    formatElapsed,
} from '../lib/snaptrade-progress';
import type { SnapTradeSyncStatusResponse } from '../types/portfolio.types';

const RETURN_PARAMS = [
    'snaptrade',
    'accounts',
    'runs',
    'connection_id',
    'reason',
    'status_code',
    'error_code',
] as const;

const VENDOR_ERROR_COPY: Record<string, string> = {
    ABANDONED:
        'The portal was closed before the connection finished. No brokerage accounts were linked.',
    ERROR: 'The brokerage returned an error before the connection completed.',
    UNKNOWN: 'The portal returned without a status. Nothing was linked.',
};

function parseRuns(raw: string | null): number[] {
    if (!raw) return [];
    return raw
        .split(',')
        .map((part) => Number.parseInt(part.trim(), 10))
        .filter((value) => Number.isFinite(value) && value > 0);
}

export function SnapTradeReturnBanner() {
    const searchParams = useSearchParams();
    const router = useRouter();
    const pathname = usePathname();
    const queryClient = useQueryClient();
    const reduceMotion = useReducedMotion();

    const kind = searchParams.get('snaptrade');
    const runs = useMemo(() => parseRuns(searchParams.get('runs')), [searchParams]);
    const accountCount = Number.parseInt(searchParams.get('accounts') ?? '0', 10) || 0;
    const reason = searchParams.get('reason');
    const vendorStatus = searchParams.get('status_code');
    const vendorError = searchParams.get('error_code');

    const { results, statuses, terminal, failed, isLoading } = useSnapTradeRunStatuses(runs);

    const completed = statuses.filter((s) => s.status === 'completed' || s.status === 'partial');
    const fetchedEvents = statuses.reduce((sum, s) => sum + s.events_appended, 0);
    const writtenHoldings = statuses.reduce((sum, s) => sum + s.holdings_written, 0);
    const erroredRuns = results.filter((r) => r.isError).length;

    const settledRef = useRef(false);
    const [dismissed, setDismissed] = useState(false);

    // A connect with every account already claimed by an in-flight sync has no
    // fresh run ids; that is still a completed link, just without new work.
    const linkingComplete = kind === 'connected' && runs.length === 0;
    const done = linkingComplete || (kind === 'connected' && terminal);
    const anyFailed = failed || (kind === 'connected' && runs.length > 0 && erroredRuns === runs.length);

    // A one-second tick keeps elapsed/estimate live between two-second polls
    // without refetching. It stops the moment the banner settles.
    const [now, setNow] = useState(() => Date.now());
    useEffect(() => {
        if (done) return;
        const id = setInterval(() => setNow(Date.now()), 1000);
        return () => clearInterval(id);
    }, [done]);

    const activeRun: SnapTradeSyncStatusResponse | null =
        statuses.find((s) => s.status === 'running') ??
        statuses.find((s) => s.status === 'pending') ??
        null;
    const stage = activeRun ? describeSyncStage(activeRun) : null;
    const elapsed = activeRun ? formatElapsed(activeRun.started_at, now) : null;
    const eta = statuses.length > 0 ? estimateConnectionRemainingSeconds(statuses, now) : null;

    useEffect(() => {
        if (!done || settledRef.current) return;
        settledRef.current = true;
        queryClient.invalidateQueries({ queryKey: QK.portfolioSnapTradeConnections() });
        queryClient.invalidateQueries({ queryKey: QK.portfolioDashboard() });
        queryClient.invalidateQueries({ queryKey: QK.portfolioOverview() });
        queryClient.invalidateQueries({ queryKey: QK.portfolioAccounts() });
        queryClient.invalidateQueries({ queryKey: QK.portfolioHoldings() });
    }, [done, queryClient]);

    if (!kind || dismissed) {
        return null;
    }

    const clear = () => {
        const params = new URLSearchParams(searchParams.toString());
        for (const key of RETURN_PARAMS) params.delete(key);
        const query = params.toString();
        router.replace(query ? `${pathname}?${query}` : pathname, { scroll: false });
        setDismissed(true);
    };

    const isError = kind !== 'connected';
    const total = runs.length;
    const progress = total > 0 ? Math.round((completed.length / total) * 100) : 0;

    const motionProps = reduceMotion
        ? {}
        : {
              initial: { opacity: 0, y: -8 },
              animate: { opacity: 1, y: 0 },
              exit: { opacity: 0, y: -8 },
              transition: { duration: 0.25, ease: 'easeOut' as const },
          };

    return (
        <AnimatePresence initial={false}>
            <motion.div
                key="snaptrade-return"
                {...motionProps}
                role="status"
                aria-live="polite"
                data-testid="snaptrade-return-banner"
                className={cn(
                    'glass-panel p-5 border',
                    isError || anyFailed
                        ? 'border-rose-500/25'
                        : done
                          ? 'border-emerald-500/25'
                          : 'border-indigo-500/25'
                )}
            >
                <div className="flex items-start gap-4">
                    <div className="mt-0.5">
                        {isError || anyFailed ? (
                            <AlertCircle className="h-6 w-6 text-rose-400" />
                        ) : done ? (
                            <CheckCircle2 className="h-6 w-6 text-emerald-400" />
                        ) : (
                            <Loader2 className="h-6 w-6 animate-spin text-indigo-400" />
                        )}
                    </div>

                    <div className="min-w-0 flex-1 space-y-2">
                        {isError ? (
                            <>
                                <p className="font-bold text-white">Connection not completed</p>
                                <p className="text-sm text-white/60">
                                    {reason ||
                                        VENDOR_ERROR_COPY[kind.toUpperCase()] ||
                                        'The brokerage connection did not complete.'}
                                </p>
                                {(vendorStatus || vendorError) && (
                                    <p className="text-xs font-mono text-white/35">
                                        {[
                                            vendorStatus ? `status_code=${vendorStatus}` : null,
                                            vendorError ? `error_code=${vendorError}` : null,
                                        ]
                                            .filter(Boolean)
                                            .join(' · ')}
                                    </p>
                                )}
                                <p className="text-xs text-white/40">
                                    Nothing was linked and no account data changed. You can try again.
                                </p>
                            </>
                        ) : done ? (
                            <>
                                <p className="font-bold text-white">
                                    {anyFailed ? 'Linked, with a sync problem' : 'Brokerage connected'}
                                </p>
                                <p className="text-sm text-white/60">
                                    {accountCount > 0
                                        ? `${accountCount} ${accountCount === 1 ? 'account' : 'accounts'} linked.`
                                        : 'Your brokerage accounts are linked.'}{' '}
                                    {anyFailed
                                        ? 'At least one initial sync failed — open Connections to retry it.'
                                        : total > 0
                                          ? `${completed.length}/${total} ${total === 1 ? 'account' : 'accounts'} finished importing${writtenHoldings > 0 ? ` · ${writtenHoldings.toLocaleString()} holdings` : ''}${fetchedEvents > 0 ? ` · ${fetchedEvents.toLocaleString()} transactions` : ''}.`
                                          : 'Your holdings and transaction history are up to date.'}
                                </p>
                            </>
                        ) : (
                            <>
                                <p className="font-bold text-white">Syncing your brokerage</p>
                                <p className="text-sm text-white/60">
                                    {stage
                                        ? `${stage.label}${accountCount > 0 ? ` for ${accountCount} ${accountCount === 1 ? 'account' : 'accounts'}` : ''}.`
                                        : `Preparing to import holdings and transaction history${accountCount > 0 ? ` for ${accountCount} ${accountCount === 1 ? 'account' : 'accounts'}` : ''}.`}
                                </p>
                                {stage?.detail && (
                                    <p
                                        className="text-xs tabular-nums text-white/45"
                                        data-testid="snaptrade-return-detail"
                                    >
                                        {stage.detail}
                                    </p>
                                )}
                                <div className="flex items-center gap-3">
                                    <div className="h-1.5 flex-1 overflow-hidden rounded-full bg-white/5">
                                        <div
                                            className="h-full rounded-full bg-indigo-500 transition-all duration-500 ease-out"
                                            style={{ width: `${progress}%` }} // stack-allow: inline-style
                                        />
                                    </div>
                                    <span className="text-xs tabular-nums text-white/40">
                                        {isLoading ? 'Starting…' : `${completed.length}/${total}`}
                                    </span>
                                </div>
                                {(elapsed || eta != null) && (
                                    <p
                                        className="flex flex-wrap items-center gap-x-2 text-xs text-white/35"
                                        data-testid="snaptrade-return-timing"
                                    >
                                        {elapsed && <span>{elapsed} elapsed</span>}
                                        {eta != null ? (
                                            <span className="tabular-nums">
                                                {elapsed ? '· ' : ''}~{formatDuration(eta)} remaining
                                            </span>
                                        ) : (
                                            <span className="tabular-nums">
                                                {elapsed ? '· ' : ''}estimating remaining time
                                            </span>
                                        )}
                                    </p>
                                )}
                            </>
                        )}
                    </div>

                    <div className="flex shrink-0 items-center gap-2">
                        {isError ? (
                            <ConnectBrokerageButton label="Try again" size="sm" variant="outline" />
                        ) : !done ? (
                            <RefreshCw className="h-4 w-4 animate-spin text-white/25" />
                        ) : null}
                        <Button
                            type="button"
                            variant="ghost"
                            size="icon"
                            className="h-8 w-8 text-white/40 hover:text-white"
                            onClick={clear}
                            aria-label="Dismiss connection status"
                            data-testid="snaptrade-return-dismiss"
                        >
                            <X className="h-4 w-4" />
                        </Button>
                    </div>
                </div>
            </motion.div>
        </AnimatePresence>
    );
}
