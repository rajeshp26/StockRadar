import { describe, expect, it } from "vitest";
import type { SnapTradeAccountSync } from "@/features/portfolio/types/portfolio.types";
import {
    describeSyncStage,
    estimateAccountRemaining,
    estimateConnectionRemainingSeconds,
    estimateSyncRemainingSeconds,
    formatDuration,
    formatElapsed,
    isSyncActive,
    isSyncTerminal,
    median,
    runDurationSeconds,
} from "@/features/portfolio/lib/snaptrade-progress";

// 2026-12-11T03:25:00.000Z — fixed clock so estimates are arithmetic, not timing.
const T0 = Date.parse("2026-12-11T03:25:00.000Z");

function run(overrides: Partial<SnapTradeAccountSync> = {}): SnapTradeAccountSync {
    return {
        sync_run_id: 1,
        status: "running",
        trigger: "manual",
        phase: "activities",
        activities_fetched: 0,
        activities_total: null,
        events_appended: 0,
        positions_fetched: 0,
        holdings_written: 0,
        started_at: new Date(T0).toISOString(),
        completed_at: null,
        error_message: null,
        ...overrides,
    };
}

describe("isSyncActive / isSyncTerminal", () => {
    it("treats pending and running as active", () => {
        expect(isSyncActive({ status: "pending" })).toBe(true);
        expect(isSyncActive({ status: "running" })).toBe(true);
    });

    it("treats terminal and absent runs as inactive", () => {
        expect(isSyncActive({ status: "completed" })).toBe(false);
        expect(isSyncActive({ status: "partial" })).toBe(false);
        expect(isSyncActive({ status: "failed" })).toBe(false);
        expect(isSyncActive(null)).toBe(false);
        expect(isSyncActive(undefined)).toBe(false);
    });

    it("classifies the three terminal states only", () => {
        expect(isSyncTerminal({ status: "completed" })).toBe(true);
        expect(isSyncTerminal({ status: "partial" })).toBe(true);
        expect(isSyncTerminal({ status: "failed" })).toBe(true);
        expect(isSyncTerminal({ status: "running" })).toBe(false);
        expect(isSyncTerminal({ status: "pending" })).toBe(false);
        expect(isSyncTerminal(null)).toBe(false);
    });
});

describe("formatDuration", () => {
    it("rounds to whole seconds and never goes negative", () => {
        expect(formatDuration(0)).toBe("0s");
        expect(formatDuration(12)).toBe("12s");
        expect(formatDuration(12.4)).toBe("12s");
        expect(formatDuration(12.6)).toBe("13s");
        expect(formatDuration(-5)).toBe("0s");
    });

    it("switches to minutes at the 60 second boundary", () => {
        expect(formatDuration(59)).toBe("59s");
        expect(formatDuration(60)).toBe("1m");
        expect(formatDuration(90)).toBe("1m 30s");
        expect(formatDuration(120)).toBe("2m");
    });

    it("switches to hours and drops a zero minute remainder", () => {
        expect(formatDuration(3599)).toBe("59m 59s");
        expect(formatDuration(3600)).toBe("1h");
        expect(formatDuration(3900)).toBe("1h 5m");
    });
});

describe("formatElapsed", () => {
    it("measures from started_at against the supplied clock", () => {
        expect(formatElapsed(new Date(T0).toISOString(), T0 + 42_000)).toBe("42s");
        expect(formatElapsed(new Date(T0).toISOString(), T0 + 95_000)).toBe("1m 35s");
    });

    it("returns null for an unparseable timestamp", () => {
        expect(formatElapsed("not-a-date", T0)).toBeNull();
    });
});

describe("describeSyncStage", () => {
    it("labels a queued run and says why nothing is happening yet", () => {
        expect(describeSyncStage(run({ status: "pending", phase: null }))).toEqual({
            label: "Queued",
            detail: "Waiting for a worker",
        });
    });

    it("names the prepare phase", () => {
        expect(describeSyncStage(run({ phase: "starting", activities_total: 10 }))).toEqual({
            label: "Preparing account",
            detail: null,
        });
    });

    it("shows fetched-of-total while paging when the vendor gave a total", () => {
        expect(
            describeSyncStage(
                run({ phase: "activities", activities_fetched: 45, activities_total: 120 })
            )
        ).toEqual({ label: "Importing transactions", detail: "45 / 120 fetched" });
    });

    it("shows a bare counter when the total is unknown", () => {
        expect(
            describeSyncStage(run({ phase: "activities", activities_fetched: 45, activities_total: null }))
        ).toEqual({ label: "Importing transactions", detail: "45 fetched" });
    });

    it("shows no counter before the first page arrives", () => {
        expect(
            describeSyncStage(run({ phase: "activities", activities_fetched: 0, activities_total: null }))
        ).toEqual({ label: "Importing transactions", detail: null });
    });

    it("does not print an x / 0 ratio when the vendor total is zero", () => {
        // The live sandbox reports pagination.total = 0 for an empty window; that is
        // "nothing to import", not "0 of 0 done".
        expect(
            describeSyncStage(run({ phase: "activities", activities_fetched: 0, activities_total: 0 }))
        ).toEqual({ label: "Importing transactions", detail: null });
        expect(
            describeSyncStage(run({ phase: "activities", activities_fetched: 7, activities_total: 0 }))
        ).toEqual({ label: "Importing transactions", detail: "7 fetched" });
    });

    it("treats a missing phase as the first data phase, not as unknown", () => {
        expect(describeSyncStage(run({ phase: null, activities_fetched: 3, activities_total: 9 }))).toEqual({
            label: "Importing transactions",
            detail: "3 / 9 fetched",
        });
    });

    it("names each later phase", () => {
        expect(describeSyncStage(run({ phase: "positions" })).label).toBe("Importing holdings");
        expect(describeSyncStage(run({ phase: "balances" })).label).toBe("Reading cash balances");
        expect(describeSyncStage(run({ phase: "finalizing" })).label).toBe("Rebuilding holdings");
        expect(describeSyncStage(run({ phase: "done" })).label).toBe("Finishing up");
    });

    it("counts applied events only when there is at least one", () => {
        expect(describeSyncStage(run({ phase: "events", events_appended: 5 }))).toEqual({
            label: "Applying transactions",
            detail: "5 events",
        });
        expect(describeSyncStage(run({ phase: "events", events_appended: 0 })).detail).toBeNull();
    });

    it("falls back to a neutral label for an unrecognised phase", () => {
        expect(describeSyncStage(run({ phase: "some_future_phase" }))).toEqual({
            label: "Syncing",
            detail: null,
        });
    });

    it("says Synced for a completed run", () => {
        expect(describeSyncStage(run({ status: "completed", phase: "done" }))).toEqual({
            label: "Synced",
            detail: null,
        });
    });

    it("translates known failure codes into user language and passes unknown ones through", () => {
        expect(
            describeSyncStage(run({ status: "partial", phase: null, error_message: "initial_sync_incomplete" }))
        ).toMatchObject({ label: "Partly synced" });
        expect(
            describeSyncStage(run({ status: "partial", phase: null, error_message: "initial_sync_incomplete" }))
                .detail
        ).toContain("preparing this account’s history");
        expect(
            describeSyncStage(run({ status: "failed", phase: null, error_message: "connection_degraded" })).detail
        ).toContain("reconnected");
        expect(
            describeSyncStage(run({ status: "failed", phase: null, error_message: "boom from vendor" })).detail
        ).toBe("boom from vendor");
    });
});

describe("estimateSyncRemainingSeconds", () => {
    it("returns null unless the run is running and paging with a usable total", () => {
        expect(estimateSyncRemainingSeconds(run({ status: "pending" }), T0)).toBeNull();
        expect(estimateSyncRemainingSeconds(run({ phase: "positions" }), T0)).toBeNull();
        expect(estimateSyncRemainingSeconds(run({ activities_total: null }), T0)).toBeNull();
        expect(estimateSyncRemainingSeconds(run({ activities_total: 0 }), T0)).toBeNull();
        expect(estimateSyncRemainingSeconds(run({ activities_fetched: 0 }), T0)).toBeNull();
    });

    it("returns null when the clock is unparseable or too young to measure a rate", () => {
        expect(
            estimateSyncRemainingSeconds(run({ started_at: "bad", activities_fetched: 5, activities_total: 50 }), T0)
        ).toBeNull();
        expect(
            estimateSyncRemainingSeconds(run({ activities_fetched: 5, activities_total: 50 }), T0 + 1_000)
        ).toBeNull();
    });

    it("divides the remaining pages by the measured pages-per-second", () => {
        // 50 fetched in 10s => 5/s; 100 left => 20s.
        expect(
            estimateSyncRemainingSeconds(run({ activities_fetched: 50, activities_total: 150 }), T0 + 10_000)
        ).toBe(20);
    });

    it("returns null once every page is already fetched", () => {
        expect(
            estimateSyncRemainingSeconds(run({ activities_fetched: 150, activities_total: 150 }), T0 + 10_000)
        ).toBeNull();
    });

    it("clamps an implausibly long projection to one hour", () => {
        expect(
            estimateSyncRemainingSeconds(run({ activities_fetched: 1, activities_total: 10_000 }), T0 + 2_000)
        ).toBe(3600);
    });

    it("clamps a sub-second projection up to one second", () => {
        // 1000 fetched in 100s => 10/s, so one page left is 0.1s — below the
        // one-second floor the UI would otherwise print as "0s left".
        expect(
            estimateSyncRemainingSeconds(run({ activities_fetched: 1000, activities_total: 1001 }), T0 + 100_000)
        ).toBe(1);
    });
});

describe("median and runDurationSeconds", () => {
    it("computes an odd and an even median", () => {
        expect(median([])).toBeNull();
        expect(median([30])).toBe(30);
        expect(median([3, 1, 2])).toBe(2);
        expect(median([4, 1, 3, 2])).toBe(2.5);
    });

    it("measures only a finished run", () => {
        expect(runDurationSeconds(run())).toBeNull();
        expect(runDurationSeconds(run({ completed_at: "bad" }))).toBeNull();
        expect(
            runDurationSeconds(
                run({ started_at: new Date(T0).toISOString(), completed_at: new Date(T0 + 30_000).toISOString() })
            )
        ).toBe(30);
    });

    it("refuses a completion that precedes the start", () => {
        expect(
            runDurationSeconds(
                run({ started_at: new Date(T0).toISOString(), completed_at: new Date(T0 - 5_000).toISOString() })
            )
        ).toBeNull();
    });
});

describe("estimateAccountRemaining", () => {
    it("prefers the measured page rate over history", () => {
        expect(
            estimateAccountRemaining(run({ activities_fetched: 50, activities_total: 150 }), 3, T0 + 10_000)
        ).toEqual({ seconds: 20, source: "measured" });
    });

    it("uses the account's own typical duration when a window is a single page", () => {
        // The live incremental case: total == fetched, so no rate exists.
        expect(
            estimateAccountRemaining(
                run({ activities_fetched: 11, activities_total: 11, phase: "positions" }),
                12,
                T0 + 2_000
            )
        ).toEqual({ seconds: 10, source: "history" });
    });

    it("gives a queued account its whole typical duration", () => {
        expect(
            estimateAccountRemaining(run({ status: "pending", phase: null }), 12, T0)
        ).toEqual({ seconds: 12, source: "queued" });
    });

    it("returns null without history or a measurement", () => {
        expect(estimateAccountRemaining(run({ phase: "positions" }), null, T0 + 1_000)).toBeNull();
        expect(estimateAccountRemaining(run({ phase: "positions" }), 0, T0 + 1_000)).toBeNull();
        expect(estimateAccountRemaining(null, 12, T0)).toBeNull();
        expect(estimateAccountRemaining(run({ status: "completed" }), 12, T0)).toBeNull();
    });

    it("withholds a number once the run has outlived its own median", () => {
        // A run that already overran its usual duration cannot be projected from
        // it; "~1s left" climbing forever would be a guess dressed as a fact.
        expect(
            estimateAccountRemaining(run({ phase: "positions" }), 12, T0 + 12_000)
        ).toBeNull();
        expect(
            estimateAccountRemaining(run({ phase: "positions", started_at: "bad" }), 12, T0)
        ).toBeNull();
    });
});

describe("estimateConnectionRemainingSeconds", () => {
    it("returns null for nothing to estimate", () => {
        expect(estimateConnectionRemainingSeconds([], T0)).toBeNull();
        expect(estimateConnectionRemainingSeconds([null, null], T0)).toBeNull();
    });

    it("returns null when every account is already finished", () => {
        expect(
            estimateConnectionRemainingSeconds(
                [run({ status: "completed", completed_at: new Date(T0).toISOString() })],
                T0
            )
        ).toBeNull();
    });

    it("sums each active account's own measured estimate", () => {
        const a = run({ activities_fetched: 50, activities_total: 150 }); // 20s at +10s
        const b = run({ activities_fetched: 10, activities_total: 50 }); // 40s at +10s
        expect(estimateConnectionRemainingSeconds([a, b], T0 + 10_000)).toBe(60);
    });

    it("gives a queued account the median of accounts that already finished", () => {
        const finished = run({
            status: "completed",
            completed_at: new Date(T0 + 40_000).toISOString(),
        });
        const queued = run({ status: "pending", phase: null });
        expect(estimateConnectionRemainingSeconds([finished, queued], T0 + 40_000)).toBe(40);
    });

    it("returns null while any active account has neither a measurement nor a fallback", () => {
        const queuedOnly = run({ status: "pending", phase: null });
        expect(estimateConnectionRemainingSeconds([queuedOnly], T0)).toBeNull();
        const pagingUnknownTotal = run({ activities_fetched: 5, activities_total: null });
        expect(estimateConnectionRemainingSeconds([pagingUnknownTotal], T0 + 10_000)).toBeNull();
    });

    it("sums historical durations across accounts that run one after another", () => {
        // The steady state on a live connection: every window is one page, so
        // each account falls back to its own last-run duration.
        const running = run({ activities_fetched: 11, activities_total: 11, phase: "positions" });
        const queued = run({ status: "pending", phase: null });
        expect(
            estimateConnectionRemainingSeconds([running, queued], T0 + 2_000, [12, 8])
        ).toBe(18);
    });

    it("withholds the total when one active account has no estimate", () => {
        // A partial sum would understate the wait: account 2 is running with no
        // denominator and no history.
        const known = run({ activities_fetched: 50, activities_total: 150 });
        const unknown = run({ phase: "positions" });
        expect(
            estimateConnectionRemainingSeconds([known, unknown], T0 + 10_000, [null, null])
        ).toBeNull();
    });
});
