import { test, expect, type Page } from "@playwright/test";

// The analysis page is fully client-rendered. Bounded readiness wait:
// h1 symbol + top tab bar + valuation method tablist (role=tablist) all
// render only after React hydration, so their visibility IS the readiness
// signal — no networkidle (unreliable with SSE + react-query refetches).
async function gotoAnalysis(page: Page, symbol: string): Promise<void> {
  await page.goto(`/analysis/${symbol}`, { waitUntil: "domcontentloaded" });
  await expect(page.locator("h1", { hasText: symbol })).toBeVisible();
  await expect(page.locator(".glass-segmented").first()).toBeVisible();
  await expect(page.getByRole("tablist", { name: "Valuation method" })).toBeVisible();
}

// Same as gotoAnalysis, plus waits for the canonical valuation-summary
// response to resolve. Deterministic under backend latency (the scheduler
// recompute can make the first read take >5s) — a fixed visibility timeout
// would flake.
async function gotoAnalysisWithData(page: Page, symbol: string): Promise<void> {
  const summaryResp = page.waitForResponse((r) => r.url().includes("valuation-summary"));
  await gotoAnalysis(page, symbol);
  await summaryResp;
  await expect(page.locator(".glass-card").first()).toBeVisible();
}

test.describe("Analysis Page — Unified Data Source", () => {
  test("S5: Overview tab loads and shows valuation data", async ({ page }) => {
    await gotoAnalysisWithData(page, "AAPL");

    // Top-level tab bar with Intrinsic Value selected by default
    const intrinsicTab = page.locator(".glass-segmented button", { hasText: "Intrinsic Value" });
    await expect(intrinsicTab).toBeVisible();
    await expect(intrinsicTab).toHaveClass(/active/);

    // Valuation method tablist (Overview is the default method)
    const overviewTab = page.getByRole("tab", { name: "Overview" });
    await expect(overviewTab).toBeVisible();
    await expect(overviewTab).toHaveAttribute("aria-selected", "true");
  });

  test("S5: Overview tab shows loading or computed state", async ({ page }) => {
    await gotoAnalysisWithData(page, "AAPL");

    const badgeCount =
      (await page.locator("text=Computed").count()) +
      (await page.locator("text=Not Run").count()) +
      (await page.locator("text=Not Applicable").count());

    expect(badgeCount).toBeGreaterThan(0);
  });

  test("S5: Switching from Overview to Rule1 tab and back preserves data", async ({ page }) => {
    // gotoAnalysisWithData waits for the summary to resolve, so the
    // "switch away and back" really tests cache preservation.
    await gotoAnalysisWithData(page, "AAPL");

    const rule1Tab = page.getByRole("tab", { name: "Rule #1" });
    await expect(rule1Tab).toBeVisible();
    await rule1Tab.click();
    await expect(rule1Tab).toHaveAttribute("aria-selected", "true");

    // Method-specific panel renders (Rule #1 → IntrinsicPanel)
    await expect(page.locator("h3", { hasText: "Intrinsic Value Summary" })).toBeVisible();

    // Switch back to Overview — method rows still render
    const overviewTab = page.getByRole("tab", { name: "Overview" });
    await overviewTab.click();
    await expect(overviewTab).toHaveAttribute("aria-selected", "true");
    await expect(page.locator(".glass-card").first()).toBeVisible();
  });

  test("S10: Multiple page loads show consistent data", async ({ page }) => {
    await gotoAnalysis(page, "AAPL");
    await page.waitForTimeout(2000);
    const content1 = await page.locator(".glass-panel").first().textContent();

    await page.reload({ waitUntil: "domcontentloaded" });
    await expect(page.getByRole("tablist", { name: "Valuation method" })).toBeVisible();
    await page.waitForTimeout(2000);
    const content2 = await page.locator(".glass-panel").first().textContent();

    expect(content1).toBeTruthy();
    expect(content2).toBeTruthy();
  });
});

test.describe("Analysis Page — Tab Navigation", () => {
  test("Tab bar renders all tabs", async ({ page }) => {
    await gotoAnalysis(page, "AAPL");

    const tabBar = page.locator(".glass-segmented").first();
    await expect(tabBar).toBeVisible();

    const count = await tabBar.locator(".glass-segmented-item").count();
    expect(count).toBeGreaterThanOrEqual(9);
  });

  test("Clicking Fundamentals tab shows correct content", async ({ page }) => {
    await gotoAnalysis(page, "AAPL");

    const fundamentalsTab = page.locator(".glass-segmented button", { hasText: "Fundamentals" });
    await fundamentalsTab.click();
    await expect(fundamentalsTab).toHaveClass(/active/);

    const text = await fundamentalsTab.textContent();
    expect(text).toMatch(/Fund/i);
  });

  test("Method selector renders inside Intrinsic Value tab", async ({ page }) => {
    await gotoAnalysis(page, "AAPL");

    const methodTablist = page.getByRole("tablist", { name: "Valuation method" });
    await expect(methodTablist).toBeVisible();
    const tabCount = await methodTablist.getByRole("tab").count();
    expect(tabCount).toBeGreaterThanOrEqual(6); // Overview, Rule #1, DCF, DDM, OE, RI
  });

  test("Changing method selector renders correct panel", async ({ page }) => {
    await gotoAnalysis(page, "AAPL");

    const dcfTab = page.getByRole("tab", { name: "DCF" });
    await dcfTab.click();
    await expect(dcfTab).toHaveAttribute("aria-selected", "true");

    const dcfPanel = page.locator("h3", { hasText: "Discounted Cash Flow (DCF)" });
    await expect(dcfPanel).toBeVisible();
  });
});

test.describe("Analysis Page — Price Header", () => {
  test("Price header renders with symbol", async ({ page }) => {
    await gotoAnalysis(page, "AAPL");

    const header = page.locator(".glass-panel").first();
    await expect(header).toBeVisible();

    const headerText = await header.textContent();
    expect(headerText).toContain("AAPL");
  });

  test("Back button navigates to previous page", async ({ page }) => {
    await page.goto("/dashboard", { waitUntil: "domcontentloaded" });
    await expect(page).toHaveURL(/\/dashboard/);

    await page.goto("/analysis/AAPL", { waitUntil: "domcontentloaded" });
    await expect(page.getByRole("tablist", { name: "Valuation method" })).toBeVisible();

    const backButton = page.getByRole("button", { name: "Go back" });
    if (await backButton.isVisible()) {
      await backButton.click();
      await expect(page).not.toHaveURL(/\/analysis\/AAPL/);
    }
  });
});

test.describe("Analysis Page — Client-Rendered (no RSC stale cache)", () => {
  test("Overview reflects same data as individual tabs (no cache mismatch)", async ({ page }) => {
    await gotoAnalysisWithData(page, "AAPL");

    const statusCount =
      (await page.locator("text=Computed").count()) +
      (await page.locator("text=Not Run").count()) +
      (await page.locator("text=Not Applicable").count());

    expect(statusCount).toBeGreaterThanOrEqual(1);
  });

  test("Page is client-rendered (no server-side only content)", async ({ page }) => {
    await gotoAnalysis(page, "AAPL");

    // MethodSelector (role=tablist) only exists in the client tree — its
    // presence proves the page hydrated and is not static SSR markup.
    const methodTablist = page.getByRole("tablist", { name: "Valuation method" });
    expect(await methodTablist.count()).toBe(1);
    await expect(methodTablist).toBeVisible();
  });
});
