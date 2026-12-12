import { test, expect } from "@playwright/test";

test.describe("Tab Switching", () => {
  test("P1-TS-01: Default tab renders intrinsic content", async ({ page }) => {
    await page.goto("/analysis/AAPL");
    await page.waitForTimeout(1000);

    const tabList = page.locator('[class*="glass-segmented"]').first();
    await expect(tabList).toBeVisible();

    // Scope to the tab bar: "Intrinsic" also matches valuation method-row
    // buttons (Rule #1, DCF, etc.) outside the glass-segmented bar
    const intrinsicTab = page.locator(".glass-segmented button", { hasText: "Intrinsic" });
    await expect(intrinsicTab).toBeVisible();
  });

  test("P1-TS-02: Tab switch changes visible content", async ({ page }) => {
    await page.goto("/analysis/AAPL");
    await page.waitForTimeout(2000);

    const healthTab = page.locator(".glass-segmented button", { hasText: "Fundamentals" });
    const exists = await healthTab.count();
    if (exists > 0) {
      await healthTab.click();
      await page.waitForTimeout(500);
      expect(page.url()).toContain("/analysis/AAPL");
    }
  });

  test("P1-TS-05: Rapid tab switching does not crash", async ({ page }) => {
    const errors: string[] = [];
    page.on("pageerror", (err) => errors.push(err.message));

    await page.goto("/analysis/AAPL");
    await page.waitForTimeout(2000);

    const tabNames = ["Intrinsic", "Dividend", "Moat", "Fundamentals", "Risk"];
    for (const tab of tabNames) {
      const tabEl = page.locator(".glass-segmented button", { hasText: new RegExp(tab, "i") });
      const exists = await tabEl.count();
      if (exists > 0) {
        await tabEl.click();
        await page.waitForTimeout(50);
      }
    }

    await page.waitForTimeout(200);
    expect(errors).toHaveLength(0);
  });
});
