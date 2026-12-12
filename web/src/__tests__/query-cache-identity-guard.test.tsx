import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, waitFor } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { QueryCacheIdentityGuard } from "@/providers/query-cache-identity-guard";

function renderGuard(userId: string | null) {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  const view = render(
    <QueryClientProvider client={queryClient}>
      <QueryCacheIdentityGuard userId={userId} />
    </QueryClientProvider>
  );
  return { queryClient, ...view };
}

function withGuard(queryClient: QueryClient, userId: string | null) {
  return (
    <QueryClientProvider client={queryClient}>
      <QueryCacheIdentityGuard userId={userId} />
    </QueryClientProvider>
  );
}

describe("QueryCacheIdentityGuard (WEB-012)", () => {
  it("clears cached user data when the authenticated identity changes", async () => {
    const { queryClient, rerender } = renderGuard("user-a");

    queryClient.setQueryData(["portfolio", "overview"], { total: 123 });
    queryClient.setQueryData(["watchlist", "main"], ["AAPL"]);
    expect(queryClient.getQueryData(["portfolio", "overview"])).toBeDefined();
    expect(queryClient.getQueryData(["watchlist", "main"])).toBeDefined();

    rerender(withGuard(queryClient, "user-b"));

    await waitFor(() => {
      expect(queryClient.getQueryData(["portfolio", "overview"])).toBeUndefined();
      expect(queryClient.getQueryData(["watchlist", "main"])).toBeUndefined();
    });
  });

  it("clears cached data on sign-out (identity becomes null)", async () => {
    const { queryClient, rerender } = renderGuard("user-a");

    queryClient.setQueryData(["portfolio", "accounts"], [{ id: 1 }]);
    expect(queryClient.getQueryData(["portfolio", "accounts"])).toBeDefined();

    rerender(withGuard(queryClient, null));

    await waitFor(() => {
      expect(queryClient.getQueryData(["portfolio", "accounts"])).toBeUndefined();
    });
  });

  it("does not clear the cache on an unrelated re-render with the same identity", async () => {
    const { queryClient, rerender } = renderGuard("user-a");

    queryClient.setQueryData(["portfolio", "overview"], { total: 123 });

    rerender(withGuard(queryClient, "user-a"));

    // Same identity — data must survive so navigation/back does not refetch.
    expect(queryClient.getQueryData(["portfolio", "overview"])).toEqual({
      total: 123,
    });
  });
});
