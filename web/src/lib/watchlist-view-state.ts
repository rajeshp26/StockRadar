/**
 * WEB-014: hydration-safe watchlist view state.
 *
 * Server and first client render always use the defaults. Persisted values are
 * read only in a post-mount effect, and invalid/unavailable storage values are
 * ignored instead of being cast into UI state.
 */

export const ALERT_FILTERS = ["all", "buy", "sell"] as const;
export type AlertFilter = (typeof ALERT_FILTERS)[number];

export const SORT_KEYS = [
  "default",
  "symbol_asc",
  "symbol_desc",
  "price_desc",
  "price_asc",
  "change_desc",
  "change_asc",
  "buy_gap_asc",
] as const;
export type SortKey = (typeof SORT_KEYS)[number];

export const VIEW_MODES = ["grid", "list", "sector"] as const;
export type ViewMode = (typeof VIEW_MODES)[number];

export interface WatchlistViewState {
  alertFilter: AlertFilter;
  sortKey: SortKey;
  viewMode: ViewMode;
}

export const DEFAULT_WATCHLIST_VIEW_STATE: WatchlistViewState = {
  alertFilter: "all",
  sortKey: "default",
  viewMode: "grid",
};

export const WATCHLIST_VIEW_STATE_KEYS = {
  alertFilter: "wl:alertFilter",
  sortKey: "wl:sortKey",
  viewMode: "wl:viewMode",
} as const;

type StorageLike = Pick<Storage, "getItem">;

function readEnum<T extends string>(
  storage: StorageLike,
  key: string,
  allowed: readonly T[],
  fallback: T,
): T {
  try {
    const value = storage.getItem(key);
    return allowed.find((candidate) => candidate === value) ?? fallback;
  } catch {
    // Private-mode / blocked storage must never break rendering.
    return fallback;
  }
}

export function readWatchlistViewState(
  storage: StorageLike | null | undefined,
): WatchlistViewState {
  if (!storage) return DEFAULT_WATCHLIST_VIEW_STATE;
  return {
    alertFilter: readEnum(
      storage,
      WATCHLIST_VIEW_STATE_KEYS.alertFilter,
      ALERT_FILTERS,
      DEFAULT_WATCHLIST_VIEW_STATE.alertFilter,
    ),
    sortKey: readEnum(
      storage,
      WATCHLIST_VIEW_STATE_KEYS.sortKey,
      SORT_KEYS,
      DEFAULT_WATCHLIST_VIEW_STATE.sortKey,
    ),
    viewMode: readEnum(
      storage,
      WATCHLIST_VIEW_STATE_KEYS.viewMode,
      VIEW_MODES,
      DEFAULT_WATCHLIST_VIEW_STATE.viewMode,
    ),
  };
}

export function writeWatchlistViewState(
  storage: StorageLike & Pick<Storage, "setItem"> | null | undefined,
  state: WatchlistViewState,
): void {
  if (!storage) return;
  try {
    storage.setItem(WATCHLIST_VIEW_STATE_KEYS.alertFilter, state.alertFilter);
    storage.setItem(WATCHLIST_VIEW_STATE_KEYS.sortKey, state.sortKey);
    storage.setItem(WATCHLIST_VIEW_STATE_KEYS.viewMode, state.viewMode);
  } catch {
    // Persistence is best-effort; the UI remains fully functional.
  }
}
