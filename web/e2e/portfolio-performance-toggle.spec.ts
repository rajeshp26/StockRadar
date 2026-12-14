import { test, expect, type Page } from '@playwright/test';
import { ensurePerformanceChartMounted } from './helpers';

// PortfolioPerformanceChart gained a Trend | Bar view toggle (ChartVariantToggle).
// This spec proves the visible behaviour that unit tests with mocked recharts
// cannot: with real recharts rendering in a real browser, the default Trend
// variant draws Area series, clicking "Bar" swaps to rendered Bar rectangles
// for the same data, and clicking "Trend" returns to Areas — with no console
// errors and the period x-axis still wired to the data.
//
// The portfolio APIs are mocked with deterministic snapshot fixtures (same
// pattern as portfolio-performance-axis.spec.ts) so the rendering can be
// asserted against a known data shape: 1Y => 12 monthly points.

const MONTH_RE = /^(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)(?:'\d{2})?$/; // "Sep" (single-year) or "Sep'25" (cross-year)

const oneYearSnapshots = [
  { date: '2025-10-01', value: 62000, cost_basis: 60000, net_deposits: 0 },
  { date: '2025-11-01', value: 63500, cost_basis: 60000, net_deposits: 0 },
  { date: '2025-12-01', value: 64800, cost_basis: 60500, net_deposits: 500 },
  { date: '2026-01-01', value: 66400, cost_basis: 61000, net_deposits: 500 },
  { date: '2026-02-01', value: 67200, cost_basis: 61200, net_deposits: 200 },
  { date: '2026-03-01', value: 68800, cost_basis: 61200, net_deposits: 0 },
  { date: '2026-04-01', value: 70300, cost_basis: 61200, net_deposits: 0 },
  { date: '2026-05-01', value: 72400, cost_basis: 61200, net_deposits: 0 },
  { date: '2026-06-01', value: 74100, cost_basis: 61200, net_deposits: 0 },
  { date: '2026-07-01', value: 75900, cost_basis: 61200, net_deposits: 0 },
  { date: '2026-08-01', value: 77600, cost_basis: 61200, net_deposits: 0 },
  { date: '2026-09-01', value: 80432.5, cost_basis: 61200, net_deposits: 0 },
];

async function mockPortfolioApis(page: Page) {
  await page.route('**/api/proxy/portfolio/accounts', (route) =>
    route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({
      accounts: [
        { account_id: 1, account_name: 'TFSA', account_type: 'TFSA', account_external_id: 'ext-1', brokerage_name: 'Wealthsimple', brokerage_code: 'WS', currency: 'CAD', is_active: true, created_at: '2024-01-01', last_import_at: '2026-05-26', holdings_count: 5, total_value: 40000, total_cost: 30000 },
      ],
    }) }));

  await page.route('**/api/proxy/portfolio/dashboard', (route) =>
    route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({
      accounts: [
        { account_id: 1, account_name: 'TFSA', account_type: 'TFSA', brokerage_name: 'Wealthsimple', currency: 'CAD', holdings_count: 5, total_value: 40000, total_cost: 30000, gain_loss: 10000, gain_loss_pct: 33.33 },
      ],
      overview: { total_value: 80432.50, total_cost_basis: 61200.00, total_gain_loss: 19232.50, total_gain_loss_pct: 31.42, ytd_dividends: 1874.35, holdings_count: 12, accounts_count: 3, value_currency: 'USD' },
    }) }));

  await page.route('**/api/proxy/portfolio/overview*', (route) =>
    route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({
      success: true,
      net_worth: 80432.50,
      total_cost_basis: 61200.00,
      total_gain_loss: 19232.50,
      total_gain_loss_pct: 31.42,
      ytd_dividends: 1874.35,
      total_holdings_count: 12,
      accounts_count: 3,
      top_holdings: [],
      account_breakdown: [
        { account_id: 1, account_name: 'TFSA', account_type: 'TFSA', brokerage_name: 'Wealthsimple', holdings_count: 5, total_value: 40000, total_cost: 30000, gain_loss: 10000, gain_loss_pct: 33.33, value_currency: 'CAD' },
      ],
      value_currency: 'USD',
    }) }));

  await page.route('**/api/proxy/portfolio/performance*', (route) => {
    const url = route.request().url();
    if (url.includes('compare')) {
      route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ success: true, period: '1Y', portfolio: [], benchmarks: [] }) });
    } else {
      route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({
        success: true,
        period: '1Y',
        snapshots: oneYearSnapshots,
        total_return: 18432.5,
        total_return_pct: 29.73,
        best_day: null,
        worst_day: null,
        data_source: 'e2e-mock',
        data_quality_flag: 'OK',
        spike_detected: false,
      }) });
    }
  });

  await page.route('**/api/proxy/portfolio/allocation*', (route) =>
    route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ success: true, group_by: 'sector', segments: [], total_value: 80000 }) }));

  await page.route('**/api/proxy/benchmarks*', (route) =>
    route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ success: true, benchmarks: [] }) }));
}

function perfPanel(page: Page) {
  return page.locator('div.panel-solid', { hasText: 'Portfolio Performance' }).first();
}

async function capturePanelEvidence(page: Page, name: string) {
  await perfPanel(page).screenshot({ path: `e2e/evidence/portfolio-performance-toggle-${name}.png` });
}

test.describe('Portfolio performance chart — Trend | Bar view toggle', () => {
  test('switches between trend Areas and rendered Bar rectangles for the same data', async ({ page }) => {
    const consoleErrors: string[] = [];
    page.on('console', (msg) => {
      if (msg.type() === 'error') consoleErrors.push(msg.text());
    });
    page.on('pageerror', (err) => consoleErrors.push(String(err)));

    await mockPortfolioApis(page);
    await page.goto('/portfolio?tab=overview', { waitUntil: 'domcontentloaded' });
    const panel = perfPanel(page);
    await ensurePerformanceChartMounted(page);

    // ── Default variant is Trend: portfolio Area + net-deposit Line ─────────
    await expect(panel.locator('.recharts-area-curve').first()).toBeVisible({ timeout: 10000 });
    const trendAreas = await panel.locator('.recharts-area-curve').count();
    expect(trendAreas).toBe(1); // portfolio
    expect(await panel.locator('.recharts-line-curve').count()).toBeGreaterThanOrEqual(1); // net deposits
    const trendBars = await panel.locator('.recharts-bar-rectangle').count();
    expect(trendBars).toBe(0);
    await capturePanelEvidence(page, 'trend-default');

    // ── Switch to Bar: rectangles for every data point replace the areas ────
    await page.getByRole('button', { name: 'Bar', exact: true }).click();
    await expect(panel.locator('.recharts-bar-rectangle').first()).toBeVisible({ timeout: 10000 });
    const barRects = await panel.locator('.recharts-bar-rectangle').count();
    // 12 monthly points → at least one bar per point (netDeposits is 0 for
    // most months, so the guarantee is a portfolio bar per date)
    expect(barRects).toBeGreaterThanOrEqual(12);
    expect(await panel.locator('.recharts-area-curve').count()).toBe(0);

    // x-axis still wired to period data in bar mode (monthly labels)
    await expect(async () => {
      const texts = await panel
        .locator('.recharts-xAxis .recharts-cartesian-axis-tick-value')
        .allTextContents();
      expect(texts.some((t) => MONTH_RE.test(t.trim()))).toBe(true);
    }).toPass({ timeout: 10000 });
    await capturePanelEvidence(page, 'bar');

    // ── Switch back to Trend: areas return ─────────────────────────────────
    await page.getByRole('button', { name: 'Trend', exact: true }).click();
    await expect(panel.locator('.recharts-area-curve').first()).toBeVisible({ timeout: 10000 });
    expect(await panel.locator('.recharts-bar-rectangle').count()).toBe(0);
    await capturePanelEvidence(page, 'back-to-trend');

    expect(consoleErrors).toEqual([]);
  });
});