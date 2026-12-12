// web/src/features/portfolio/lib/snaptrade-progress.ts
//
// One vocabulary for an in-flight SnapTrade sync, shared by the connections
// list and the portal return banner. The backend reports the real stage and
// counters; this module only turns them into words and a rate-based estimate,
// never an invented percentage.

import type { SnapTradeAccountSync } from '../types/portfolio.types';

export type SyncProgressFields = Pick<
    SnapTradeAccountSync,
    | 'status'
    | 'phase'
    | 'activities_fetched'
    | 'activities_total'
    | 'events_appended'
    | 'positions_fetched'
    | 'holdings_written'
    | 'started_at'
    | 'completed_at'
    | 'error_message'
>;

export function isSyncActive(run: Pick<SyncProgressFields, 'status'> | null | undefined): boolean {
    return run?.status === 'pending' || run?.status === 'running';
}

export function isSyncTerminal(run: Pick<SyncProgressFields, 'status'> | null | undefined): boolean {
    return (
        run?.status === 'completed' ||
        run?.status === 'partial' ||
        run?.status === 'failed'
    );
}

/** Compact duration for elapsed/remaining labels: 12s, 1m 20s, 1h 5m. */
export function formatDuration(totalSeconds: number): string {
    const seconds = Math.max(0, Math.round(totalSeconds));
    if (seconds < 60) return `${seconds}s`;
    const minutes = Math.floor(seconds / 60);
    const rest = seconds % 60;
    if (minutes < 60) return rest > 0 ? `${minutes}m ${rest}s` : `${minutes}m`;
    const hours = Math.floor(minutes / 60);
    const restMinutes = minutes % 60;
    return restMinutes > 0 ? `${hours}h ${restMinutes}m` : `${hours}h`;
}

export function formatElapsed(startedAt: string, nowMs = Date.now()): string | null {
    const started = Date.parse(startedAt);
    if (Number.isNaN(started)) return null;
    return formatDuration((nowMs - started) / 1000);
}

function humanizeError(message: string | null): string | null {
    if (!message) return null;
    switch (message) {
        case 'initial_sync_incomplete':
            return 'The brokerage is still preparing this account’s history. It will sync automatically.';
        case 'pagination_incomplete':
            return 'The transaction window was too large for one run; the next run continues where this one stopped.';
        case 'connection_degraded':
            return 'The broker link needs to be reconnected before the next sync.';
        default:
            return message;
    }
}

export interface SyncStage {
    label: string;
    detail: string | null;
}

export function describeSyncStage(run: SyncProgressFields): SyncStage {
    if (run.status === 'pending') {
        return { label: 'Queued', detail: 'Waiting for a worker' };
    }

    if (run.status === 'running') {
        switch (run.phase) {
            case 'activities':
            case null:
            case undefined:
                // A vendor "total: 0" means an empty window, not progress: printing
                // "0 / 0 fetched" reads like a stall, so only a positive total earns
                // the x / y form.
                return {
                    label: 'Importing transactions',
                    detail:
                        run.activities_total != null && run.activities_total > 0
                            ? `${run.activities_fetched.toLocaleString()} / ${run.activities_total.toLocaleString()} fetched`
                            : run.activities_fetched > 0
                              ? `${run.activities_fetched.toLocaleString()} fetched`
                              : null,
                };
            case 'starting':
                return { label: 'Preparing account', detail: null };
            case 'positions':
                return { label: 'Importing holdings', detail: null };
            case 'events':
                return {
                    label: 'Applying transactions',
                    detail:
                        run.events_appended > 0
                            ? `${run.events_appended.toLocaleString()} events`
                            : null,
                };
            case 'balances':
                return { label: 'Reading cash balances', detail: null };
            case 'finalizing':
                return { label: 'Rebuilding holdings', detail: null };
            case 'done':
                return { label: 'Finishing up', detail: null };
            default:
                return { label: 'Syncing', detail: null };
        }
    }

    if (run.status === 'completed') {
        return { label: 'Synced', detail: null };
    }

    if (run.status === 'partial') {
        return { label: 'Partly synced', detail: humanizeError(run.error_message) };
    }

    return { label: 'Sync failed', detail: humanizeError(run.error_message) };
}

/**
 * Rate-based estimate for the transaction-paging phase.
 *
 * Only returns a number when the vendor gave a pagination total and at least one
 * page has been fetched. Before that it returns null and the UI says
 * "estimating" rather than printing a guess. Phases after paging are short and
 * have no measurable denominator, so they return null too ("finishing up").
 */
export function estimateSyncRemainingSeconds(
    run: SyncProgressFields,
    nowMs = Date.now()
): number | null {
    if (run.status !== 'running' || run.phase !== 'activities') return null;
    const total = run.activities_total;
    const fetched = run.activities_fetched;
    if (total == null || total <= 0 || fetched <= 0) return null;

    const started = Date.parse(run.started_at);
    if (Number.isNaN(started)) return null;
    const elapsedSeconds = (nowMs - started) / 1000;
    if (elapsedSeconds < 2) return null;

    const rate = fetched / elapsedSeconds;
    if (!Number.isFinite(rate) || rate <= 0) return null;

    const remaining = (total - fetched) / rate;
    if (!Number.isFinite(remaining) || remaining <= 0) return null;
    // Clamp to a sane window: below a second reads as noise, and an hour left
    // for a paging loop means the rate estimate is not meaningful.
    return Math.min(Math.max(remaining, 1), 3600);
}

export function median(values: number[]): number | null {
    if (values.length === 0) return null;
    const sorted = [...values].sort((a, b) => a - b);
    const middle = Math.floor(sorted.length / 2);
    return sorted.length % 2 === 0
        ? (sorted[middle - 1] + sorted[middle]) / 2
        : sorted[middle];
}

/**
 * Where a remaining-time number came from, so the UI never presents a guess as
 * a measurement.
 *
 * - `measured`: the vendor reported a page total for this window and at least
 *   one page has landed, so the rate is real.
 * - `history`: no denominator (an incremental window is usually one page, which
 *   makes `total` equal `fetched`), so this account's own recent run median
 *   stands in for a duration.
 * - `queued`: the run has not started, so the whole typical duration remains.
 */
export type EstimateSource = 'measured' | 'history' | 'queued';

export interface RemainingEstimate {
    seconds: number;
    source: EstimateSource;
}

/**
 * Remaining seconds for one account, or null when no honest number exists.
 *
 * A run that has already outlived its own median returns null rather than
 * climbing to a permanent "~1s left": past the usual duration the history says
 * nothing useful about what is left.
 */
export function estimateAccountRemaining(
    run: SyncProgressFields | null | undefined,
    typicalSeconds: number | null | undefined,
    nowMs = Date.now()
): RemainingEstimate | null {
    if (!run || isSyncTerminal(run)) return null;

    const measured = estimateSyncRemainingSeconds(run, nowMs);
    if (measured != null) return { seconds: measured, source: 'measured' };

    if (typicalSeconds == null || typicalSeconds <= 0) return null;
    if (run.status === 'pending') return { seconds: typicalSeconds, source: 'queued' };

    const started = Date.parse(run.started_at);
    if (Number.isNaN(started)) return null;
    const remaining = typicalSeconds - (nowMs - started) / 1000;
    if (remaining <= 1) return null;
    return { seconds: Math.min(remaining, 3600), source: 'history' };
}

export function runDurationSeconds(run: SyncProgressFields): number | null {
    if (!run.completed_at) return null;
    const started = Date.parse(run.started_at);
    const completed = Date.parse(run.completed_at);
    if (Number.isNaN(started) || Number.isNaN(completed) || completed < started) return null;
    return (completed - started) / 1000;
}

/**
 * Aggregate remaining time for a connection whose accounts sync sequentially.
 *
 * Active accounts use the strongest estimate available for them: a measured
 * page rate, then their own historical duration. A queued account has no data
 * yet, so it borrows that account's typical duration, else the median duration
 * of accounts that already finished on this connection. If nothing is known
 * about an active account the whole total is withheld: a partial sum presented
 * as the connection's remaining time would understate the wait.
 *
 * `typicalSeconds` is index-aligned with `runs` and may be omitted.
 */
export function estimateConnectionRemainingSeconds(
    runs: Array<SyncProgressFields | null>,
    nowMs = Date.now(),
    typicalSeconds: Array<number | null | undefined> = []
): number | null {
    const completedDurations = runs
        .map((run) => (run ? runDurationSeconds(run) : null))
        .filter((value): value is number => value != null);
    const fallback = median(completedDurations);

    let remaining = 0;
    let sawAnything = false;
    for (let index = 0; index < runs.length; index += 1) {
        const run = runs[index];
        if (!run || isSyncTerminal(run)) continue;
        sawAnything = true;
        const ownEstimate = estimateAccountRemaining(run, typicalSeconds[index], nowMs);
        if (ownEstimate != null) {
            remaining += ownEstimate.seconds;
            continue;
        }
        if (run.status === 'pending' && fallback != null) {
            remaining += fallback;
            continue;
        }
        return null;
    }
    return sawAnything ? remaining : null;
}
