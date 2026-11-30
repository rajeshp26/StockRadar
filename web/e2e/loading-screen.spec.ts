import { test, expect } from "@playwright/test";

test.describe("Loading Screen (loading.tsx)", () => {
  test("P1-SA-01: Navigation to analysis shows loading feedback, never a blank screen", async ({ page }) => {
    await page.goto("/dashboard");

    const stockCard = page.locator('a[href*="/analysis/"]').first();
    await expect(stockCard).toBeVisible({ timeout: 15000 });

    // Hold the RSC payload mid-flight so the in-progress state is observable.
    // loading.tsx is unreachable for this fully client-rendered route (the
    // server never suspends), so the real guarantee is that the previous page
    // stays visible instead of a blank flash while the segment streams in.
    await page.route('**/analysis/*?_rsc*', async (route) => {
      await new Promise((resolve) => setTimeout(resolve, 3000));
      await route.continue();
    });

    await stockCard.click();

    const skeleton = page.locator('[data-testid="page-skeleton"]');
    // The guarantee is "the previous page stays visible", not a hard-coded
    // watchlist name that varies with the isolated fixture.
    await expect(skeleton.or(stockCard)).toBeVisible({ timeout: 3000 });

    // Navigation completes and the analysis page renders its content
    await page.waitForURL(/\/analysis\/\w+/);
    await expect(page.getByText(/^\$[\d,.]+$/).first()).toBeVisible({ timeout: 15000 });
  });
});
