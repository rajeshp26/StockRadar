import { test, expect, type Page } from '@playwright/test';
import { ensurePerformanceChartMounted } from './helpers';

// The performance chart lives on the Overview tab (PortfolioOverview ->
// PortfolioPerformanceChart). Its TimePeriodSelector offers 1W / 1M / 1Y /
// YTD / All Time (no 1D). The x-axis of every period is driven by
// chart-time-axis.ts (getDateAxis -> ticks + tickFormat), so each period
// renders a distinct label pattern:
//   1W  -> EEE           (e.g. "Mon")
//   1M  -> MMM d         (e.g. "Sep 5")
//   YTD -> MMM           (e.g. "Jan")     — a single calendar year
//   1Y  -> MMM'yy        (e.g. "Sep'25")  — the trailing window crosses a year
//   ALL -> Qn'yy         (e.g. "Q1'25")   — spans up to 8 years are quarterly;
//                                           longer histories collapse to yyyy
// Mocked snapshots are period-specific so the chart has data in the right
// granularity for each preset.

const MONTH_RE = /^(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)$/;
const MONTH_YEAR_RE = /^[A-Z][a-z]{2}'\d{2}$/;
const MONTH_DAY_RE = /^[A-Z][a-z]{2} \d{1,2}$/;
const QUARTER_RE = /^Q[1-4]'\d{2}$/;
const WEEKDAY_RE = /^(Mon|Tue|Wed|Thu|Fri|Sat|Sun)$/;
const YEAR_RE = /^20\d\d$/;

const allTime10y: { date: string; value: number; cost_basis: number; net_deposits: number }[] = [
  { date: '2016-01-01', value: 30000, cost_basis: 30000, net_deposits: 0 },
  { date: '2017-01-01', value: 34000, cost_basis: 34000, net_deposits: 0 },
  { date: '2018-01-01', value: 39000, cost_basis: 39000, net_deposits: 0 },
  { date: '2019-01-01', value: 45000, cost_basis: 45000, net_deposits: 0 },
  { date: '2020-01-01', value: 48000, cost_basis: 48000, net_deposits: 0 },
  { date: '2021-01-01', value: 53000, cost_basis: 53000, net_deposits: 0 },
  { date: '2022-01-01', value: 56000, cost_basis: 56000, net_deposits: 0 },
  { date: '2023-01-01', value: 59000, cost_basis: 59000, net_deposits: 0 },
  { date: '2024-01-01', value: 63000, cost_basis: 61000, net_deposits: 2000 },
  { date: '2025-01-01', value: 68000, cost_basis: 61500, net_deposits: 500 },
  { date: '2026-01-01', value: 80432.5, cost_basis: 61200, net_deposits: 0 },
];

function monthKey(date: Date): string {
  return `${date.getFullYear()}-${String(date.getMonth() + 1).padStart(2, '0')}-01`;
}

// 2021-01-01 .. 2026-07-01 = ~5.49 years: the span that used to render
// repeating "Jan ... Jul ..." labels. Regression fixture for the ALL axis.
function allTime5y(): { date: string; value: number; cost_basis: number; net_deposits: number }[] {
  const snapshots: { date: string; value: number; cost_basis: number; net_deposits: number }[] = [];
  for (let m = 0; m < 67; m++) {
    snapshots.push({ date: monthKey(new Date(2021, m, 1)), value: 50000 + m * 400, cost_basis: 49000, net_deposits: 0 });
  }
  return snapshots;
}

function performancePayload(period: string, allSpan: '10y' | '5y' = '10y') {
  const snapshots = (() => {
    switch (period) {
      case '1M':
        return [
          { date: '2026-09-05', value: 78000, cost_basis: 61200, net_deposits: 0 },
          { date: '2026-09-10', value: 78500, cost_basis: 61200, net_deposits: 0 },
          { date: '2026-09-15', value: 79100, cost_basis: 61200, net_deposits: 0 },
          { date: '2026-09-20', value: 79800, cost_basis: 61200, net_deposits: 0 },
          { date: '2026-09-25', value: 80100, cost_basis: 61200, net_deposits: 0 },
          { date: '2026-09-30', value: 80432.5, cost_basis: 61200, net_deposits: 0 },
        ];
      case '1W':
        return [
          { date: '2026-09-09', value: 77000, cost_basis: 61200, net_deposits: 0 },
          { date: '2026-09-10', value: 77500, cost_basis: 61200, net_deposits: 0 },
          { date: '2026-09-11', value: 78100, cost_basis: 61200, net_deposits: 0 },
          { date: '2026-09-14', value: 78900, cost_basis: 61200, net_deposits: 0 },
          { date: '2026-09-15', value: 80432.5, cost_basis: 61200, net_deposits: 0 },
        ];
      case 'YTD':
        return [
          { date: '2026-01-01', value: 64000, cost_basis: 61200, net_deposits: 0 },
          { date: '2026-02-01', value: 66000, cost_basis: 61200, net_deposits: 0 },
          { date: '2026-03-01', value: 67500, cost_basis: 61200, net_deposits: 0 },
          { date: '2026-04-01', value: 69000, cost_basis: 61200, net_deposits: 0 },
          { date: '2026-05-01', value: 71000, cost_basis: 61200, net_deposits: 0 },
          { date: '2026-06-01', value: 73000, cost_basis: 61200, net_deposits: 0 },
          { date: '2026-07-01', value: 75000, cost_basis: 61200, net_deposits: 0 },
          { date: '2026-08-01', value: 77000, cost_basis: 61200, net_deposits: 0 },
          { date: '2026-09-01', value: 80432.5, cost_basis: 61200, net_deposits: 0 },
        ];
      case '1Y':
        return [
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
      case 'ALL':
      default:
        return allSpan === '5y' ? allTime5y() : allTime10y;
    }
  })();

  return {
    success: true,
    period,
    snapshots,
    total_return: snapshots[snapshots.length - 1].value - snapshots[0].value,
    total_return_pct:
      ((snapshots[snapshots.length - 1].value - snapshots[0].value) / snapshots[0].value) * 100,
    best_day: null,
    worst_day: null,
    data_source: 'e2e-mock',
    data_quality_flag: 'OK',
    spike_detected: false,
  };
}

async function mockPortfolioApis(page: Page, allSpan: '10y' | '5y' = '10y') {
  // Accounts list — used by the shell's account selector
  await page.route('**/api/proxy/portfolio/accounts', (route) =>
    route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({
      accounts: [
        { account_id: 1, account_name: 'TFSA', account_type: 'TFSA', account_external_id: 'ext-1', brokerage_name: 'Wealthsimple', brokerage_code: 'WS', currency: 'CAD', is_active: true, created_at: '2024-01-01', last_import_at: '2026-05-26', holdings_count: 5, total_value: 40000, total_cost: 30000 },
        { account_id: 2, account_name: 'RRSP', account_type: 'RRSP', account_external_id: 'ext-2', brokerage_name: 'Wealthsimple', brokerage_code: 'WS', currency: 'CAD', is_active: true, created_at: '2024-01-01', last_import_at: '2026-05-26', holdings_count: 4, total_value: 25000, total_cost: 20000 },
      ],
    }) }));

  // Dashboard bundle — consumed by PortfolioTabShell for the account list
  await page.route('**/api/proxy/portfolio/dashboard', (route) =>
    route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({
      accounts: [
        { account_id: 1, account_name: 'TFSA', account_type: 'TFSA', brokerage_name: 'Wealthsimple', currency: 'CAD', holdings_count: 5, total_value: 40000, total_cost: 30000, gain_loss: 10000, gain_loss_pct: 33.33 },
        { account_id: 2, account_name: 'RRSP', account_type: 'RRSP', brokerage_name: 'Wealthsimple', currency: 'CAD', holdings_count: 4, total_value: 25000, total_cost: 20000, gain_loss: 5000, gain_loss_pct: 25.00 },
      ],
      overview: { total_value: 80432.50, total_cost_basis: 61200.00, total_gain_loss: 19232.50, total_gain_loss_pct: 31.42, ytd_dividends: 1874.35, holdings_count: 12, accounts_count: 3, value_currency: 'USD' },
    }) }));

  // Overview bundle — KPI cards read /portfolio/overview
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
      top_holdings: [
        { company_id: 1, symbol: 'AAPL', company_name: 'Apple Inc.', quantity: 50, current_price: 180.50, current_value: 9025.00, total_cost: 7500.00, unrealized_gain_loss: 1525.00, unrealized_gain_loss_pct: 20.33, value_currency: 'USD' },
      ],
      account_breakdown: [
        { account_id: 1, account_name: 'TFSA', account_type: 'TFSA', brokerage_name: 'Wealthsimple', holdings_count: 5, total_value: 40000, total_cost: 30000, gain_loss: 10000, gain_loss_pct: 33.33, value_currency: 'CAD' },
      ],
      value_currency: 'USD',
    }) }));

  // Performance — branch on the requested period so each preset returns
  // period-appropriate snapshot granularity
  await page.route('**/api/proxy/portfolio/performance*', (route) => {
    const url = route.request().url();
    if (url.includes('compare'))
      route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ success: true, period: '1Y', portfolio: [] , benchmarks: [] }) });
    else {
      const period = new URL(url).searchParams.get('period') ?? '1Y';
      route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(performancePayload(period, allSpan)) });
    }
  });

  // AllocationDonutCard renders on the Overview tab
  await page.route('**/api/proxy/portfolio/allocation*', (route) =>
    route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ success: true, group_by: 'sector', segments: [{ segment: 'Technology', value: 50000, weight: 62.5, count: 2, gain_loss: 10000 }, { segment: 'Energy', value: 30000, weight: 37.5, count: 1, gain_loss: -2000 }], total_value: 80000 }) }));

  // Benchmark dropdown list
  await page.route('**/api/proxy/benchmarks*', (route) =>
    route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ success: true, benchmarks: [{ symbol: '^GSPC', name: 'S&P 500', category: 'US Large Cap' }] }) }));
}

// Scope tick assertions to the performance chart's x-axis only. Other charts
// on the overview tab (e.g. allocation donut) have their own axes; the
// performance panel is the only one headed "Portfolio Performance".
function perfTickLabels(page: Page) {
  return page
    .locator('.glass-panel', { hasText: 'Portfolio Performance' })
    .locator('.recharts-xAxis .recharts-cartesian-axis-tick-value');
}

async function waitForAnyLabel(
  page: Page,
  pattern: RegExp,
  panel: ReturnType<typeof perfTickLabels>
) {
  await expect(async () => {
    const texts = await panel.allTextContents();
    expect(texts.some((t) => pattern.test(t.trim()))).toBe(true);
  }).toPass({ timeout: 10000 });
}

// G6 counts PNG artifacts as browser evidence; capture after the assertion
// so the shot only contains actually-rendered ticks.
async function capturePanelEvidence(page: Page, name: string) {
  await page
    .locator('.glass-panel', { hasText: 'Portfolio Performance' })
    .screenshot({ path: `e2e/evidence/portfolio-performance-axis-${name}.png` });
}

test.describe('Portfolio performance chart — period axis labels', () => {

  test.beforeEach(async ({ page }) => {
    await mockPortfolioApis(page);
  });

  test('1M renders day (MMM d) tick labels', async ({ page }) => {
    await page.goto('/portfolio?tab=overview', { waitUntil: 'domcontentloaded' });
    await ensurePerformanceChartMounted(page);
    await page.getByRole('button', { name: '1M', exact: true }).click();
    await waitForAnyLabel(page, MONTH_DAY_RE, perfTickLabels(page));
    const texts = (await perfTickLabels(page).allTextContents()).map((t) => t.trim());
    expect(texts.every((t) => MONTH_DAY_RE.test(t))).toBe(true);
    expect(new Set(texts).size).toBe(texts.length);
    await capturePanelEvidence(page, '1M');
  });

  test('1W renders weekday (EEE) tick labels', async ({ page }) => {
    await page.goto('/portfolio?tab=overview', { waitUntil: 'domcontentloaded' });
    await ensurePerformanceChartMounted(page);
    await page.getByRole('button', { name: '1W', exact: true }).click();
    await waitForAnyLabel(page, WEEKDAY_RE, perfTickLabels(page));
    await capturePanelEvidence(page, '1W');
  });

  test('YTD renders month (MMM) tick labels — every label, no repeats', async ({ page }) => {
    await page.goto('/portfolio?tab=overview', { waitUntil: 'domcontentloaded' });
    await ensurePerformanceChartMounted(page);
    await page.getByRole('button', { name: 'YTD', exact: true }).click();
    await waitForAnyLabel(page, MONTH_RE, perfTickLabels(page));
    const texts = (await perfTickLabels(page).allTextContents()).map((t) => t.trim());
    expect(texts.every((t) => MONTH_RE.test(t))).toBe(true);
    expect(new Set(texts).size).toBe(texts.length);
    await capturePanelEvidence(page, 'YTD');
  });

  test("1Y (default) renders month+year (MMM'yy) tick labels — every label, no repeats", async ({ page }) => {
    await page.goto('/portfolio?tab=overview', { waitUntil: 'domcontentloaded' });
    await ensurePerformanceChartMounted(page);
    await waitForAnyLabel(page, MONTH_YEAR_RE, perfTickLabels(page));
    const texts = (await perfTickLabels(page).allTextContents()).map((t) => t.trim());
    expect(texts.every((t) => MONTH_YEAR_RE.test(t))).toBe(true);
    expect(new Set(texts).size).toBe(texts.length);
    await capturePanelEvidence(page, '1Y');
  });

  test('All Time renders yearly (yyyy) tick labels on a 10-year span', async ({ page }) => {
    await page.goto('/portfolio?tab=overview', { waitUntil: 'domcontentloaded' });
    await ensurePerformanceChartMounted(page);
    await page.getByRole('button', { name: 'All Time', exact: true }).click();
    await waitForAnyLabel(page, YEAR_RE, perfTickLabels(page));
    await capturePanelEvidence(page, 'ALL');
  });

  test("All Time renders quarter (Qn'yy) labels on a ~5.5-year span, never month labels", async ({ page }) => {
    // Regression for the 5.5-year timeline: the ALL range renders its quarters
    // rather than collapsing to a handful of year labels, and never a repeating
    // "Jan ... Jul ..." month grid.
    await mockPortfolioApis(page, '5y');
    await page.goto('/portfolio?tab=overview', { waitUntil: 'domcontentloaded' });
    await ensurePerformanceChartMounted(page);
    await page.getByRole('button', { name: 'All Time', exact: true }).click();
    await waitForAnyLabel(page, QUARTER_RE, perfTickLabels(page));
    const texts = (await perfTickLabels(page).allTextContents()).map((t) => t.trim());
    expect(texts.length).toBeGreaterThanOrEqual(2);
    expect(texts.every((t) => QUARTER_RE.test(t))).toBe(true);
    expect(texts.some((t) => MONTH_RE.test(t))).toBe(false);
    expect(new Set(texts).size).toBe(texts.length);
    await capturePanelEvidence(page, 'ALL-5Y');
  });
});