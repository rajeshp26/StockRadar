// web/src/features/portfolio/hooks/useSnapTrade.ts
//
// SnapTrade brokerage connection hooks: list, connect (portal hand-off),
// manual sync, disconnect, and sync-run polling for the return screen.

import { useMutation, useQueries, useQuery, useQueryClient } from "@tanstack/react-query";
import { useServices } from "@/shared/contexts/ServiceContext";
import { useToast } from "@/hooks/use-toast";
import { QK } from "@/lib/query-keys";
import { GC } from "@/lib/query-client";
import type {
    SnapTradeConnectionSummary,
    SnapTradeSyncStatusResponse,
} from "../types/portfolio.types";

const CONNECTIONS_STALE = 30 * 1000;
const SYNC_POLL_MS = 2000;

function invalidatePortfolio(queryClient: ReturnType<typeof useQueryClient>) {
    queryClient.invalidateQueries({ queryKey: QK.portfolioSnapTradeConnections() });
    queryClient.invalidateQueries({ queryKey: QK.portfolioDashboard() });
    queryClient.invalidateQueries({ queryKey: QK.portfolioOverview() });
    queryClient.invalidateQueries({ queryKey: QK.portfolioAccounts() });
    queryClient.invalidateQueries({ queryKey: QK.portfolioHoldings() });
}

export function invalidatePortfolioAfterSync(queryClient: ReturnType<typeof useQueryClient>) {
    invalidatePortfolio(queryClient);
}

function hasActiveSync(connections: SnapTradeConnectionSummary[] | undefined): boolean {
    return Boolean(
        connections?.some((connection) =>
            connection.accounts.some(
                (account) =>
                    account.sync?.status === 'pending' || account.sync?.status === 'running'
            )
        )
    );
}

/**
 * List the owner's brokerage connections (active, degraded, revoked,
 * superseded). Revoked/superseded rows are kept so history stays visible.
 *
 * While any account is syncing the list polls every two seconds so the stage
 * and counters advance in place; otherwise it stays idle.
 */
export function useSnapTradeConnections() {
    const { portfolioService } = useServices();

    return useQuery<SnapTradeConnectionSummary[], Error>({
        queryKey: QK.portfolioSnapTradeConnections(),
        queryFn: () => portfolioService.getSnapTradeConnections(),
        staleTime: CONNECTIONS_STALE,
        gcTime: GC.PORTFOLIO,
        retry: 1,
        refetchInterval: (query) => (hasActiveSync(query.state.data) ? SYNC_POLL_MS : false),
    });
}

/**
 * Start the vendor portal session. On success the caller performs the
 * redirect (the portal lives on the vendor's origin).
 */
export function useConnectSnapTrade() {
    const { portfolioService } = useServices();

    return useMutation({
        mutationFn: (reconnectAuthorizationId?: string) =>
            portfolioService.connectBrokerage(reconnectAuthorizationId),
        onError: (error: Error) => {
            // Toast is emitted at the call site so the message can name the
            // action that failed (connect vs reconnect).
            console.error("SnapTrade connect failed:", error);
        },
    });
}

/**
 * Open the vendor portal in update mode (repair an existing link).
 */
export function useReconnectSnapTrade() {
    const { portfolioService } = useServices();

    return useMutation({
        mutationFn: (connectionId: number) =>
            portfolioService.reconnectSnapTradeConnection(connectionId),
        onError: (error: Error) => {
            console.error("SnapTrade reconnect failed:", error);
        },
    });
}

/**
 * Ask the backend to enqueue a sync for every account on the connection.
 */
export function useSyncSnapTradeConnection() {
    const { portfolioService } = useServices();
    const queryClient = useQueryClient();
    const { toast } = useToast();

    return useMutation({
        mutationFn: (connectionId: number) =>
            portfolioService.syncSnapTradeConnection(connectionId),
        onSuccess: (result) => {
            invalidatePortfolio(queryClient);
            toast({
                title: result.enqueued > 0 ? "Sync Started" : "Already Syncing",
                description:
                    result.enqueued > 0
                        ? "Your brokerage data is being refreshed."
                        : "A sync for this connection is already in progress.",
            });
        },
        onError: (error: Error) => {
            toast({
                title: "Sync Failed",
                description: error.message || "Could not start the sync.",
                variant: "destructive",
            });
        },
    });
}

/**
 * Revoke a connection. History is retained by the backend; the row is kept
 * and marked revoked. `vendor_revoked: false` means the local revoke stands
 * but the upstream link could not be closed — surfaced, never hidden.
 */
export function useDisconnectSnapTradeConnection() {
    const { portfolioService } = useServices();
    const queryClient = useQueryClient();
    const { toast } = useToast();

    return useMutation({
        mutationFn: (connectionId: number) =>
            portfolioService.disconnectSnapTradeConnection(connectionId),
        onSuccess: (result) => {
            invalidatePortfolio(queryClient);
            if (result.vendor_revoked) {
                toast({
                    title: "Brokerage Disconnected",
                    description:
                        "The link was revoked. Your transaction history is kept.",
                });
            } else {
                toast({
                    title: "Disconnected Locally",
                    description:
                        result.vendor_error
                            ? `The broker link could not be revoked upstream: ${result.vendor_error}`
                            : "The broker link could not be revoked upstream. Please retry.",
                    variant: "destructive",
                });
            }
        },
        onError: (error: Error) => {
            toast({
                title: "Disconnect Failed",
                description: error.message || "Could not disconnect the broker.",
                variant: "destructive",
            });
        },
    });
}

/**
 * Poll a single sync run until it reaches a terminal state.
 */
export function useSnapTradeSyncStatus(syncRunId: number | null) {
    const { portfolioService } = useServices();

    return useQuery<SnapTradeSyncStatusResponse, Error>({
        queryKey: QK.portfolioSnapTradeSyncStatus(syncRunId ?? 0),
        queryFn: () => portfolioService.getSnapTradeSyncStatus(syncRunId!),
        enabled: !!syncRunId,
        refetchInterval: (query) => {
            const status = query.state.data?.status;
            return status === "completed" || status === "partial" || status === "failed"
                ? false
                : SYNC_POLL_MS;
        },
        staleTime: 1000,
        gcTime: 0,
        retry: 1,
    });
}

/**
 * Poll several sync runs (multi-account connect) and report aggregate state.
 */
export function useSnapTradeRunStatuses(syncRunIds: number[]) {
    const { portfolioService } = useServices();

    const results = useQueries({
        queries: syncRunIds.map((syncRunId) => ({
            queryKey: QK.portfolioSnapTradeSyncStatus(syncRunId),
            queryFn: () => portfolioService.getSnapTradeSyncStatus(syncRunId),
            refetchInterval: (query: { state: { data?: SnapTradeSyncStatusResponse } }) => {
                const status = query.state.data?.status;
                return status === "completed" || status === "partial" || status === "failed"
                    ? false
                    : SYNC_POLL_MS;
            },
            staleTime: 1000,
            gcTime: 0,
            retry: 1,
        })),
    });

    const statuses = results
        .map((r) => r.data)
        .filter((r): r is SnapTradeSyncStatusResponse => !!r);

    const terminal = statuses.length > 0 && statuses.length === syncRunIds.length
        && statuses.every((s) => s.status === "completed" || s.status === "partial" || s.status === "failed");
    const failed = statuses.some((s) => s.status === "failed");

    return {
        results,
        statuses,
        terminal,
        failed,
        isLoading: results.some((r) => r.isLoading),
    };
}
