import { test, expect } from "@playwright/test";

test.describe("Race Condition Elimination", () => {
  test("P0-LP-01: Stock cards use <Link> instead of router.push", async ({ page }) => {
    await page.goto("/dashboard");

    // Wait for the first card instead of a fixed delay — stock data can
    // take longer than 1s to hydrate on slower runs (esp. mobile)
    const links = page.locator('a[href^="/analysis/"]');
    await expect(links.first()).toBeVisible({ timeout: 15000 });

    const linkCount = await links.count();
    expect(linkCount).toBeGreaterThan(0);
  });

  test("P0-LP-02: Stock list rows use <Link> instead of button", async ({ page }) => {
    await page.goto("/dashboard");

    const analyseLinks = page.locator('a[href^="/analysis/"]');
    await expect(analyseLinks.first()).toBeVisible({ timeout: 15000 });

    const count = await analyseLinks.count();
    expect(count).toBeGreaterThan(0);
  });

  test("P0-RC-03: Rapid double-click does not trigger two navigations", async ({ page }) => {
    await page.goto("/dashboard");

    const card = page.locator('a[href^="/analysis/"]').first();
    await expect(card).toBeVisible({ timeout: 15000 });

    // dblclick fires both clicks before the navigation can detach the card —
    // clicking the same locator twice in sequence fails because the first
    // click navigates away
    await card.dblclick();

    await page.waitForURL(/\/analysis\/\w+/);
    expect(page.url()).toMatch(/\/analysis\/[A-Z]+$/);
  });

  test("P0-RC-04: No console errors during navigation", async ({ page }) => {
    const errors: string[] = [];
    page.on("pageerror", (err) => errors.push(err.message));

    await page.goto("/dashboard");
    await page.waitForTimeout(500);

    const cards = page.locator('a[href^="/analysis/"]');
    const count = await cards.count();
    for (let i = 0; i < Math.min(count, 3); i++) {
      await cards.nth(i).click();
      await page.waitForURL(/\/analysis\/\w+/);
      await page.waitForTimeout(200);
      await page.goBack();
      await page.waitForURL("/dashboard");
      await page.waitForTimeout(200);
    }

    expect(errors).toHaveLength(0);
  });
});
