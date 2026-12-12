"use client";

import { useEffect } from "react";
import { useQueryClient } from "@tanstack/react-query";

/**
 * WEB-012: clears the whole React Query cache whenever the authenticated
 * identity changes (sign-in, account switch, sign-out). Cached portfolio and
 * watchlist data are user-specific and must never outlive the session that
 * fetched them — e.g. on a shared browser.
 *
 * Rendered inside AuthProvider (which sits inside QueryClientProvider) so both
 * the current identity and the QueryClient are in scope.
 */
export function QueryCacheIdentityGuard({ userId }: { userId: string | null }) {
  const queryClient = useQueryClient();

  useEffect(() => {
    queryClient.clear();
  }, [userId, queryClient]);

  return null;
}
