import { describe, expect, it, vi } from "vitest";

import {
  DEFAULT_WATCHLIST_VIEW_STATE,
  WATCHLIST_VIEW_STATE_KEYS,
  readWatchlistViewState,
  writeWatchlistViewState,
} from "@/lib/watchlist-view-state";

function fakeStorage(initial: Record<string, string> = {}) {
  const data = new Map(Object.entries(initial));
  return {
    getItem: vi.fn((key: string) => data.get(key) ?? null),
    setItem: vi.fn((key: string, value: string) => {
      data.set(key, value);
    }),
    snapshot: () => Object.fromEntries(data),
  };
}

describe("watchlist view state (WEB-014)", () => {
  it("uses defaults with no storage (server render)", () => {
    expect(readWatchlistViewState(null)).toEqual(DEFAULT_WATCHLIST_VIEW_STATE);
  });

  it("restores valid persisted values", () => {
    const storage = fakeStorage({
      [WATCHLIST_VIEW_STATE_KEYS.alertFilter]: "sell",
      [WATCHLIST_VIEW_STATE_KEYS.sortKey]: "change_desc",
      [WATCHLIST_VIEW_STATE_KEYS.viewMode]: "sector",
    });

    expect(readWatchlistViewState(storage)).toEqual({
      alertFilter: "sell",
      sortKey: "change_desc",
      viewMode: "sector",
    });
  });

  it("ignores malformed persisted values instead of casting them", () => {
    const storage = fakeStorage({
      [WATCHLIST_VIEW_STATE_KEYS.alertFilter]: "<script>",
      [WATCHLIST_VIEW_STATE_KEYS.sortKey]: "nope",
      [WATCHLIST_VIEW_STATE_KEYS.viewMode]: "matrix",
    });

    expect(readWatchlistViewState(storage)).toEqual(DEFAULT_WATCHLIST_VIEW_STATE);
  });

  it("survives storage access errors", () => {
    const storage = {
      getItem: () => {
        throw new Error("storage disabled");
      },
    };

    expect(readWatchlistViewState(storage)).toEqual(DEFAULT_WATCHLIST_VIEW_STATE);
  });

  it("writes all three keys from the current state", () => {
    const storage = fakeStorage();

    writeWatchlistViewState(storage, {
      alertFilter: "buy",
      sortKey: "buy_gap_asc",
      viewMode: "list",
    });

    expect(storage.snapshot()).toEqual({
      [WATCHLIST_VIEW_STATE_KEYS.alertFilter]: "buy",
      [WATCHLIST_VIEW_STATE_KEYS.sortKey]: "buy_gap_asc",
      [WATCHLIST_VIEW_STATE_KEYS.viewMode]: "list",
    });
  });

  it("does not throw when persistence is blocked", () => {
    const storage = {
      getItem: () => null,
      setItem: () => {
        throw new Error("quota exceeded");
      },
    };

    expect(() =>
      writeWatchlistViewState(storage, DEFAULT_WATCHLIST_VIEW_STATE),
    ).not.toThrow();
  });
});
