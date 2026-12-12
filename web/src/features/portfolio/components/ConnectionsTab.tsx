// web/src/features/portfolio/components/ConnectionsTab.tsx
//
// Brokerage connection management: list every connection (including revoked
// and superseded history), sync an account link on demand, repair a degraded
// link through the vendor portal, and revoke a link without deleting history.
//
// A sync is a multi-page vendor read. The backend reports its real stage and
// counters (`account.sync`), and this view polls while any run is active so the
// user watches accounts advance instead of a spinner that means nothing.

'use client';

import { useEffect, useRef, useState } from 'react';
import { useQueryClient } from '@tanstack/react-query';
import {
    AlertCircle,
    Building2,
    CheckCircle2,
    Clock,
    Link2,
    Loader2,
    RefreshCw,
    ShieldCheck,
    Unplug,
} from 'lucide-react';
import {
    AlertDialog,
    AlertDialogAction,
    AlertDialogCancel,
    AlertDialogContent,
    AlertDialogDescription,
    AlertDialogFooter,
    AlertDialogHeader,
    AlertDialogTitle,
    AlertDialogTrigger,
} from '@/components/ui/alert-dialog';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Skeleton } from '@/components/ui/skeleton';
import { cn } from '@/lib/utils';
import { ConnectBrokerageButton } from './ConnectBrokerageButton';
import {
    invalidatePortfolioAfterSync,
    useDisconnectSnapTradeConnection,
    useSnapTradeConnections,
    useSyncSnapTradeConnection,
} from '../hooks/useSnapTrade';
import {
    describeSyncStage,
    estimateAccountRemaining,
    estimateConnectionRemainingSeconds,
    formatDuration,
    formatElapsed,
    isSyncActive,
} from '../lib/snaptrade-progress';
import type {
    SnapTradeAccountSummary,
    SnapTradeConnectionSummary,
    SnapTradeAccountSync,
} from '../types/portfolio.types';

const STATUS_META: Record<
    SnapTradeConnectionSummary['status'],
    { label: string; className: string }
> = {
    active: {
        label: 'Connected',
        className: 'border-emerald-500/25 bg-emerald-500/10 text-emerald-300',
    },
    degraded: {
        label: 'Needs attention',
        className: 'border-amber-500/25 bg-amber-500/10 text-amber-300',
    },
    error: {
        label: 'Error',
        className: 'border-rose-500/25 bg-rose-500/10 text-rose-300',
    },
    revoked: {
        label: 'Disconnected',
        className: 'border-white/10 bg-white/5 text-white/50',
    },
    superseded: {
        label: 'Replaced',
        className: 'border-violet-500/25 bg-violet-500/10 text-violet-300',
    },
};

function formatRelative(value: string | null, now: number): string {
    if (!value) return 'Never synced';
    const then = new Date(value).getTime();
    if (Number.isNaN(then)) return 'Never synced';
    const seconds = Math.max(0, Math.round((now - then) / 1000));
    if (seconds < 60) return 'Synced just now';
    const minutes = Math.round(seconds / 60);
    if (minutes < 60) return `Synced ${minutes}m ago`;
    const hours = Math.round(minutes / 60);
    if (hours < 24) return `Synced ${hours}h ago`;
    const days = Math.round(hours / 24);
    return `Synced ${days}d ago`;
}

const ACTIONABLE = new Set(['active', 'degraded', 'error']);

function activeRuns(connection: SnapTradeConnectionSummary): Array<SnapTradeAccountSync | null> {
    return connection.accounts.map((account) => account.sync);
}

function AccountSyncState({
    account,
    now,
}: {
    account: SnapTradeAccountSummary;
    now: number;
}) {
    const run = account.sync;

    if (run && isSyncActive(run)) {
        const stage = describeSyncStage(run);
        const estimate = estimateAccountRemaining(run, account.typical_sync_seconds, now);
        return (
            <span
                className="flex flex-col items-end gap-0.5 text-xs"
                data-testid="snaptrade-account-sync"
                data-status={run.status}
                data-phase={run.phase ?? ''}
                data-activities-fetched={run.activities_fetched}
                data-activities-total={run.activities_total ?? ''}
            >
                <span className="flex items-center gap-1.5 text-indigo-300">
                    <Loader2 className="h-3 w-3 animate-spin" />
                    {stage.label}
                </span>
                {stage.detail && (
                    <span
                        className="tabular-nums text-white/40"
                        data-testid="snaptrade-account-sync-detail"
                    >
                        {stage.detail}
                    </span>
                )}
                {estimate != null && (
                    <span
                        className="tabular-nums text-white/30"
                        title={
                            estimate.source === 'measured'
                                ? 'Measured from the pages fetched so far'
                                : 'Estimated from this account’s previous syncs'
                        }
                    >
                        ~{formatDuration(estimate.seconds)} left
                    </span>
                )}
            </span>
        );
    }

    if (run?.status === 'failed') {
        return (
            <span
                className="flex max-w-[18rem] flex-col items-end text-xs"
                data-testid="snaptrade-account-sync"
                data-status="failed"
                title={run.error_message ?? undefined}
            >
                <span className="flex items-center gap-1.5 text-rose-300">
                    <AlertCircle className="h-3 w-3" />
                    {describeSyncStage(run).label}
                </span>
                {run.error_message && (
                    <span className="truncate text-white/35">{run.error_message}</span>
                )}
            </span>
        );
    }

    if (run?.status === 'partial') {
        return (
            <span
                className="flex max-w-[18rem] flex-col items-end text-xs"
                data-testid="snaptrade-account-sync"
                data-status="partial"
                title={describeSyncStage(run).detail ?? undefined}
            >
                <span className="flex items-center gap-1.5 text-amber-300">
                    <AlertCircle className="h-3 w-3" />
                    {describeSyncStage(run).label}
                </span>
            </span>
        );
    }

    if (account.last_positions_sync) {
        return (
            <span className="text-xs text-white/35">
                {formatRelative(account.last_positions_sync, now)}
            </span>
        );
    }

    return <span className="text-xs text-white/35">Awaiting first sync</span>;
}

function ConnectionCard({
    connection,
    now,
}: {
    connection: SnapTradeConnectionSummary;
    now: number;
}) {
    const sync = useSyncSnapTradeConnection();
    const disconnect = useDisconnectSnapTradeConnection();
    const [confirmOpen, setConfirmOpen] = useState(false);

    const meta = STATUS_META[connection.status];
    const canSync = ACTIONABLE.has(connection.status);
    const isRevoked = connection.status === 'revoked';
    const isSuperseded = connection.status === 'superseded';
    const title = connection.institution_name || 'Brokerage connection';

    const runs = activeRuns(connection);
    const typicals = connection.accounts.map((account) => account.typical_sync_seconds);
    const active = runs.filter((run) => run && isSyncActive(run));
    const syncing = active.length > 0;
    const totalAccounts = connection.accounts.length;
    const doneAccounts = runs.filter(
        (run) => run?.status === 'completed' || run?.status === 'partial'
    ).length;
    const eta = syncing ? estimateConnectionRemainingSeconds(runs, now, typicals) : null;
    const activeRun = active[0] ?? null;
    const elapsed = activeRun ? formatElapsed(activeRun.started_at, now) : null;

    return (
        <div
            className={cn(
                'glass-card p-5',
                isSuperseded && 'opacity-70',
                connection.status === 'degraded' || connection.status === 'error'
                    ? 'border-amber-500/20'
                    : undefined
            )}
            data-testid="snaptrade-connection-card"
            data-status={connection.status}
            data-syncing={syncing ? 'true' : 'false'}
        >
            <div className="flex flex-wrap items-start justify-between gap-3">
                <div className="flex items-start gap-3">
                    <div className="flex h-11 w-11 items-center justify-center rounded-xl bg-white/5 ring-1 ring-white/10">
                        <Building2 className="h-5 w-5 text-indigo-300" />
                    </div>
                    <div>
                        <div className="flex flex-wrap items-center gap-2">
                            <h4 className="text-base font-bold text-white">{title}</h4>
                            <Badge variant="outline" className={cn('border', meta.className)}>
                                {meta.label}
                            </Badge>
                            {syncing && (
                                <Badge
                                    variant="outline"
                                    className="border-indigo-500/25 bg-indigo-500/10 text-indigo-300"
                                >
                                    <Loader2 className="mr-1 h-3 w-3 animate-spin" />
                                    Syncing
                                </Badge>
                            )}
                        </div>
                        {syncing ? (
                            <p className="mt-1 flex flex-wrap items-center gap-x-1.5 text-xs text-white/40">
                                <Loader2 className="h-3 w-3 animate-spin text-indigo-300" />
                                <span>
                                    {doneAccounts}/{totalAccounts} accounts synced
                                </span>
                                {elapsed && <span>· {elapsed} elapsed</span>}
                                {eta != null && (
                                    <span className="tabular-nums">
                                        · ~{formatDuration(eta)} left
                                    </span>
                                )}
                            </p>
                        ) : (
                            <p className="mt-1 flex items-center gap-1.5 text-xs text-white/40">
                                <Clock className="h-3 w-3" />
                                {formatRelative(connection.last_synced_at, now)}
                            </p>
                        )}
                    </div>
                </div>

                <div className="flex flex-wrap items-center gap-2">
                    {canSync && (
                        <Button
                            type="button"
                            variant="outline"
                            size="sm"
                            className="glass-button-secondary"
                            onClick={() => sync.mutate(connection.connection_id)}
                            disabled={sync.isPending || syncing}
                            data-testid="snaptrade-sync-now"
                        >
                            {sync.isPending || syncing ? (
                                <Loader2 className="mr-2 h-3.5 w-3.5 animate-spin" />
                            ) : (
                                <RefreshCw className="mr-2 h-3.5 w-3.5" />
                            )}
                            {syncing ? 'Syncing…' : 'Sync now'}
                        </Button>
                    )}

                    {connection.status !== 'superseded' && (
                        <ConnectBrokerageButton
                            reconnectConnectionId={
                                connection.status === 'revoked'
                                    ? undefined
                                    : connection.connection_id
                            }
                            label="Reconnect"
                            size="sm"
                            variant="outline"
                        />
                    )}

                    {!isRevoked && !isSuperseded && (
                        <AlertDialog open={confirmOpen} onOpenChange={setConfirmOpen}>
                            <AlertDialogTrigger asChild>
                                <Button
                                    type="button"
                                    variant="ghost"
                                    size="sm"
                                    className="text-rose-300/80 hover:bg-rose-500/10 hover:text-rose-300"
                                    data-testid="snaptrade-disconnect"
                                >
                                    <Unplug className="mr-2 h-3.5 w-3.5" />
                                    Disconnect
                                </Button>
                            </AlertDialogTrigger>
                            <AlertDialogContent className="glass-panel border-white/10">
                                <AlertDialogHeader>
                                    <AlertDialogTitle className="text-white">
                                        Disconnect {title}?
                                    </AlertDialogTitle>
                                    <AlertDialogDescription className="text-white/60">
                                        Future updates from this brokerage will stop. Your
                                        transaction and holdings history is kept, so performance
                                        and tax data are unaffected.
                                    </AlertDialogDescription>
                                </AlertDialogHeader>
                                <AlertDialogFooter>
                                    <AlertDialogCancel className="glass-button-secondary">
                                        Cancel
                                    </AlertDialogCancel>
                                    <AlertDialogAction
                                        className="bg-rose-600 text-white hover:bg-rose-500"
                                        onClick={() => disconnect.mutate(connection.connection_id)}
                                        data-testid="snaptrade-disconnect-confirm"
                                    >
                                        Disconnect
                                    </AlertDialogAction>
                                </AlertDialogFooter>
                            </AlertDialogContent>
                        </AlertDialog>
                    )}
                </div>
            </div>

            {syncing && totalAccounts > 0 && (
                <div className="mt-4" data-testid="snaptrade-sync-progress">
                    <div className="h-1.5 overflow-hidden rounded-full bg-white/5">
                        <div
                            className="h-full rounded-full bg-indigo-500 transition-all duration-500 ease-out"
                            style={{
                                width: `${Math.round((doneAccounts / totalAccounts) * 100)}%`,
                            }} // stack-allow: inline-style
                        />
                    </div>
                </div>
            )}

            {isSuperseded && (
                <p className="mt-3 text-xs text-white/40">
                    This link was replaced by a newer connection. History is retained here for
                    reference.
                </p>
            )}

            {connection.accounts.length === 0 ? (
                <p className="mt-4 text-sm text-white/40">
                    No accounts are mapped to this connection.
                </p>
            ) : (
                <ul className="mt-4 divide-y divide-white/5 rounded-xl border border-white/5 bg-black/10">
                    {connection.accounts.map((account) => (
                        <li
                            key={account.account_id}
                            className="flex flex-wrap items-center justify-between gap-2 px-4 py-3"
                        >
                            <div className="min-w-0">
                                <p className="truncate text-sm font-medium text-white/85">
                                    {account.display_name || `Account ${account.account_id}`}
                                </p>
                                <p className="text-xs text-white/35">
                                    {account.masked_number
                                        ? `••••${account.masked_number.replace(/^[•*]+/, '')}`
                                        : 'Number unavailable'}
                                    {account.position_authority
                                        ? ' · Holdings authority'
                                        : ' · Activities only'}
                                </p>
                            </div>
                            <AccountSyncState account={account} now={now} />
                        </li>
                    ))}
                </ul>
            )}
        </div>
    );
}

function EmptyState() {
    return (
        <div className="glass-panel p-8" data-testid="snaptrade-empty-state">
            <div className="mx-auto max-w-xl text-center">
                <div className="mx-auto mb-4 flex h-14 w-14 items-center justify-center rounded-2xl bg-indigo-500/10 ring-1 ring-indigo-500/25">
                    <Link2 className="h-7 w-7 text-indigo-300" />
                </div>
                <h3 className="text-xl font-black text-white">Connect your brokerage</h3>
                <p className="mx-auto mt-2 max-w-md text-sm text-white/50">
                    Link Wealthsimple, Questrade, IBKR and 20+ other institutions to
                    automatically import holdings and transaction history. Read-only — this app
                    can never place trades.
                </p>
                <div className="mt-6 flex justify-center">
                    <ConnectBrokerageButton variant="default" />
                </div>
                <div className="mx-auto mt-8 grid max-w-lg grid-cols-1 gap-3 text-left sm:grid-cols-3">
                    {[
                        { icon: ShieldCheck, text: 'Read-only access' },
                        { icon: RefreshCw, text: 'Automatic daily sync' },
                        { icon: CheckCircle2, text: 'History preserved' },
                    ].map(({ icon: Icon, text }) => (
                        <div
                            key={text}
                            className="flex items-center gap-2 rounded-lg bg-white/[0.03] px-3 py-2 text-xs text-white/50"
                        >
                            <Icon className="h-3.5 w-3.5 text-emerald-400" />
                            {text}
                        </div>
                    ))}
                </div>
            </div>
        </div>
    );
}

export function ConnectionsTab() {
    const { data: connections, isLoading, isError, refetch } = useSnapTradeConnections();
    const queryClient = useQueryClient();

    const anyActive = Boolean(
        connections?.some((connection) =>
            connection.accounts.some((account) => isSyncActive(account.sync))
        )
    );
    const wasActive = useRef(anyActive);

    // When the last active run finishes, refresh the portfolio read models so
    // the new holdings/transactions appear without a manual reload.
    useEffect(() => {
        if (wasActive.current && !anyActive) {
            invalidatePortfolioAfterSync(queryClient);
        }
        wasActive.current = anyActive;
    }, [anyActive, queryClient]);

    const now = Date.now();

    if (isLoading) {
        return (
            <div className="space-y-4" data-testid="snaptrade-connections-loading">
                <Skeleton className="h-32 w-full rounded-2xl" />
                <Skeleton className="h-32 w-full rounded-2xl" />
            </div>
        );
    }

    if (isError) {
        return (
            <div className="glass-panel p-8 text-center">
                <AlertCircle className="mx-auto mb-3 h-8 w-8 text-rose-400" />
                <p className="font-bold text-white">Could not load connections</p>
                <p className="mt-1 text-sm text-white/50">
                    The brokerage service is temporarily unavailable.
                </p>
                <Button
                    variant="outline"
                    className="glass-button-secondary mt-4"
                    onClick={() => refetch()}
                >
                    <RefreshCw className="mr-2 h-4 w-4" />
                    Try again
                </Button>
            </div>
        );
    }

    if (!connections || connections.length === 0) {
        return <EmptyState />;
    }

    const connected = connections.filter((c) => ACTIONABLE.has(c.status));
    const history = connections.filter((c) => !ACTIONABLE.has(c.status));

    return (
        <div className="space-y-6" data-testid="snaptrade-connections">
            <div className="flex flex-wrap items-center justify-between gap-3">
                <div>
                    <h3 className="text-lg font-black text-white">Brokerage connections</h3>
                    <p className="text-sm text-white/45">
                        {connected.length > 0
                            ? `${connected.length} live ${connected.length === 1 ? 'connection' : 'connections'}`
                            : 'No live connections'}
                        {history.length > 0 ? ` · ${history.length} in history` : ''}
                    </p>
                </div>
                <ConnectBrokerageButton />
            </div>

            {connected.length > 0 && (
                <div className="space-y-4">
                    {connected.map((connection) => (
                        <ConnectionCard
                            key={connection.connection_id}
                            connection={connection}
                            now={now}
                        />
                    ))}
                </div>
            )}

            {history.length > 0 && (
                <div className="space-y-3">
                    <h4 className="text-xs font-semibold uppercase tracking-wider text-white/35">
                        History
                    </h4>
                    <div className="space-y-4">
                        {history.map((connection) => (
                            <ConnectionCard
                                key={connection.connection_id}
                                connection={connection}
                                now={now}
                            />
                        ))}
                    </div>
                </div>
            )}

            <p className="flex items-center gap-2 text-xs text-white/30">
                <ShieldCheck className="h-3.5 w-3.5" />
                Connections are read-only and secured by SnapTrade. Disconnecting never deletes
                your history.
            </p>
        </div>
    );
}
