import { test, expect } from "@playwright/test";

test.describe("SSE & Adaptive Polling", () => {
  test("P2-SS-04: SSE provides price data to avoid flash of empty state", async ({ page }) => {
    await page.goto("/analysis/AAPL");

    // Either the page loading skeleton or the price must be visible while
    // the data streams in — never a blank/empty state
    const priceEl = page.getByText(/^\$[\d,.]+$/).first();
    const pageSkeleton = page.locator('[data-testid="page-skeleton"]');
    await expect(priceEl.or(pageSkeleton)).toBeVisible({ timeout: 15000 });

    // SSE/adaptive polling eventually delivers the live price
    await expect(priceEl).toBeVisible({ timeout: 15000 });
  });

  test("P0-PB-02: Price appears on analysis page", async ({ page }) => {
    await page.goto("/analysis/AAPL");

    // Header price is first in DOM; method-row values also match the regex
    const priceEl = page.getByText(/^\$[\d,.]+$/).first();
    await expect(priceEl).toBeVisible({ timeout: 10000 });
  });
});
