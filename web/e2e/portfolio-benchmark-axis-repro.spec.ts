import { test, expect, type Page, type Locator } from '@playwright/test';
import fs from 'fs';
import path from 'path';
import { ensurePerformanceChartMounted } from './helpers';

// REPRODUCTION SPEC — portfolio performance chart x-axis vs benchmark.
//
// Reported symptom:
//   With a benchmark disabled, switching 1M / 1Y / YTD / All Time adjusts the
//   x-axis to the selected window. With a benchmark enabled, switching 1Y <->
//   All Time leaves the x-axis spanning the benchmark's full history.
//
// These tests assert the contract, not the implementation:
//   * the compare payload for a period must be clipped to that period, and
//   * the rendered 1Y x-axis must only label dates inside the 1Y window.
//
// They are EXPECTED TO FAIL while the defect exists; that is the reproduction.

const BENCHMARKS = ['SPY', 'QQQ'];
const EVIDENCE_DIR = path.join(__dirname, 'evidence');

function perfPanel(page: Page): Locator {
  return page.locator('div.panel-solid', { hasText: 'Portfolio Performance' }).first();
}

function xTickLabels(page: Page): Locator {
  return perfPanel(page).locator(
    '.recharts-xAxis .recharts-cartesian-axis-tick-value'
  );
}

async function fetchCompare(page: Page, period: string): Promise<any> {
  const res = await page.request.get(
    `/api/proxy/portfolio/performance/compare?period=${period}&benchmarks=${BENCHMARKS.join(',')}`
  );
  expect(res.ok(), `compare ${period} HTTP ${res.status()}`).toBe(true);
  return res.json();
}

async function enableBenchmarks(page: Page) {
  const panel = perfPanel(page);
  const opener = panel.getByRole('button', { name: /Compare|^SPY|^QQQ/ }).first();
  await opener.click();
  for (const sym of BENCHMARKS) {
    await panel.getByRole('option', { name: new RegExp(`^${sym}`) }).first().click();
  }
  // Scope to this selector's wrapper: a pointer-events-none watchlist overlay
  // elsewhere in the app shares these utility classes and is not clickable.
  const backdrop = opener.locator('xpath=..').locator(':scope > .fixed.inset-0.z-40');
  // Dispatch on the overlay: backdrop-filter on the glass panel clips the fixed
  // box, so a viewport-coordinate click can be intercepted by panel content.
  await backdrop.dispatchEvent('click');
  await expect(backdrop).toHaveCount(0, { timeout: 10_000 });
}

async function waitForCompareSettled(page: Page) {
  const panel = perfPanel(page);
  await expect
    .poll(
      async () =>
        (await panel.getByText('Loading benchmark data...').count()) === 0
          ? 'loaded'
          : 'loading',
      { timeout: 90_000, message: 'benchmark compare request must settle' }
    )
    .toBe('loaded');
}

async function selectPeriod(page: Page, label: string) {
  const button = page.getByRole('button', { name: label, exact: true });
  await button.click();
  await expect(button).toHaveClass(/active/);
}

async function readAxis(page: Page): Promise<{ ticks: string[]; height: number }> {
  await expect(xTickLabels(page).first()).toBeVisible({ timeout: 30_000 });
  const ticks = (await xTickLabels(page).allTextContents())
    .map((t) => t.trim())
    .filter(Boolean);
  const box = await perfPanel(page).boundingBox();
  return { ticks, height: box?.height ?? 0 };
}

function yearsIn(ticks: string[]): number[] {
  const years = new Set<number>();
  for (const t of ticks) {
    const yy = t.match(/'(\d{2})$/);
    const yyyy = t.match(/^(20\d{2})$/);
    if (yy) years.add(2000 + Number(yy[1]));
    else if (yyyy) years.add(Number(yyyy[1]));
    // Bare "MMM" labels carry no year; they are single-year spans by design.
  }
  return [...years].sort();
}

// Recharts chooses tick density from the available width. A narrow viewport can
// render only current-year labels for a 1Y window; a wide one may also render a
// previous-year label. The contract is "no tick predates the 1Y window", not
// "both calendar years must appear".
function yearsInsideOneYearWindow(ticks: string[]): boolean {
  const currentYear = new Date().getFullYear();
  return yearsIn(ticks).every(
    (year) => year >= currentYear - 1 && year <= currentYear
  );
}

test.describe('REPRO: benchmark leaks pre-window dates into the performance chart', () => {
  test.describe.configure({ timeout: 240_000 });

  test.beforeEach(async ({ page }) => {
    await page.goto('/portfolio?tab=overview', { waitUntil: 'domcontentloaded' });
    await ensurePerformanceChartMounted(page);
  });

  test('API: compare series is clipped to the selected window', async ({ page }) => {
    const report: Record<string, any> = {};

    for (const period of ['1Y', 'YTD', 'ALL']) {
      const payload = await fetchCompare(page, period);
      const portfolioDates = (payload.portfolio ?? []).map((p: any) => p.date).sort();
      const spyDates = (payload.benchmarks ?? [])
        .find((b: any) => b.symbol === 'SPY')
        ?.data.map((p: any) => p.date)
        .sort() ?? [];

      report[period] = {
        portfolio: {
          points: portfolioDates.length,
          first: portfolioDates[0],
          last: portfolioDates.at(-1),
        },
        spy: {
          points: spyDates.length,
          first: spyDates[0],
          last: spyDates.at(-1),
        },
      };
    }

    fs.mkdirSync(EVIDENCE_DIR, { recursive: true });
    fs.writeFileSync(
      path.join(EVIDENCE_DIR, 'benchmark-axis-repro-api.json'),
      JSON.stringify(report, null, 2)
    );
    console.log('API window report:\n' + JSON.stringify(report, null, 2));

    for (const period of ['1Y', 'YTD', 'ALL']) {
      const { portfolio, spy } = report[period];
      expect(
        spy.first >= portfolio.first,
        `${period}: benchmark series must not start before the portfolio window ` +
          `(portfolio starts ${portfolio.first}, benchmark starts ${spy.first})`
      ).toBe(true);
    }
  });

  test('UI: 1Y x-axis stays inside the 1Y window when a benchmark is enabled', async ({ page }) => {
    await enableBenchmarks(page);
    await waitForCompareSettled(page);

    await selectPeriod(page, '1Y');
    await waitForCompareSettled(page);

    const oneYear = await readAxis(page);
    await perfPanel(page).screenshot({ path: 'e2e/evidence/repro-1Y-with-benchmark.png' });

    await selectPeriod(page, 'All Time');
    await waitForCompareSettled(page);
    const allTime = await readAxis(page);
    await perfPanel(page).screenshot({ path: 'e2e/evidence/repro-ALL-with-benchmark.png' });

    const report = {
      oneYear,
      allTime,
      oneYearYears: yearsIn(oneYear.ticks),
      allTimeYears: yearsIn(allTime.ticks),
    };
    fs.mkdirSync(EVIDENCE_DIR, { recursive: true });
    fs.writeFileSync(
      path.join(EVIDENCE_DIR, 'benchmark-axis-repro-ui.json'),
      JSON.stringify(report, null, 2)
    );
    console.log('UI axis report:\n' + JSON.stringify(report, null, 2));

    // The reported 1Y window ends 2026-10-23; it begins 2025-10-23.
    // A correct 1Y axis therefore labels only 2025 and 2026.
    expect(
      yearsInsideOneYearWindow(oneYear.ticks),
      `1Y x-axis labels include a date outside the 1Y window. ` +
        `Ticks: ${oneYear.ticks.join(' | ')}`
    ).toBe(true);

    // And switching 1Y -> All Time must change the axis domain/labels.
    expect(
      oneYear.ticks.join('|'),
      'the 1Y and All Time x-axes are identical, so the window selector has no effect'
    ).not.toEqual(allTime.ticks.join('|'));
  });

  test('CONTROL: without a benchmark the 1Y x-axis stays inside the 1Y window', async ({ page }) => {
    await selectPeriod(page, '1Y');
    const oneYear = await readAxis(page);

    expect(
      yearsInsideOneYearWindow(oneYear.ticks),
      `1Y control ticks include a date outside the 1Y window: ${oneYear.ticks.join(' | ')}`
    ).toBe(true);
  });
});
