import { test, expect, type Page, type Locator } from '@playwright/test';

// Real-stack end-to-end proof for the two reported defects:
//   1. cumulative net deposits must not go down on any period or chart variant;
//   2. selecting a benchmark must keep the currency axis (no percent switch)
//      and keep net deposits visible.
//
// The spec runs against the live backend and the real account data. It never
// issues its own performance requests: it records the responses the chart
// already fetched, so the assertions are against exactly what the UI rendered
// and the 20/minute performance limit is untouched.

const PERIODS = [
  { label: '1M', period: '1M' },
  { label: '1Y', period: '1Y' },
  { label: 'YTD', period: 'YTD' },
  { label: 'All Time', period: 'ALL' },
] as const;

type Snapshot = { date: string; value: number; cost_basis: number; net_deposits: number };

function perfPanel(page: Page): Locator {
  return page.locator('div.panel-solid', { hasText: 'Portfolio Performance' }).first();
}

function dataTable(page: Page): Locator {
  return perfPanel(page).locator('table.sr-only');
}

function yAxisLabels(page: Page): Locator {
  return perfPanel(page).locator('.recharts-yAxis .recharts-cartesian-axis-tick-value');
}

function parseMoney(text: string | null): number {
  const cleaned = (text ?? '').replace(/[^0-9.-]/g, '');
  return Number(cleaned);
}

async function mountChart(page: Page): Promise<void> {
  await page.goto('/portfolio?tab=overview', { waitUntil: 'domcontentloaded' });
  const heading = page.getByText('Portfolio Performance', { exact: true });
  for (let i = 0; i < 12; i++) {
    if (await heading.count()) break;
    await page.evaluate(() => window.scrollBy(0, 400));
    await page.waitForTimeout(250);
  }
  await expect(heading).toBeVisible({ timeout: 30_000 });
  await expect(dataTable(page)).toHaveCount(1, { timeout: 30_000 });
}

async function firstRowDate(page: Page): Promise<string> {
  return (
    (await dataTable(page).locator('tbody tr').first().locator('td').first().textContent()) ?? ''
  ).trim();
}

async function selectPeriod(page: Page, label: string): Promise<void> {
  const beforeDate = await firstRowDate(page);
  const beforeCount = await dataTable(page).locator('tbody tr').count();
  const button = page.getByRole('button', { name: label, exact: true });
  await button.click();
  await expect(button).toHaveClass(/active/);
  await expect
    .poll(
      async () => {
        const date = await firstRowDate(page);
        const count = await dataTable(page).locator('tbody tr').count();
        return date !== beforeDate || count !== beforeCount;
      },
      { timeout: 45_000, message: `${label}: chart table did not move to the requested window` }
    )
    .toBe(true);
}

async function netDepositsFromTable(page: Page): Promise<number[]> {
  const rows = dataTable(page).locator('tbody tr');
  const count = await rows.count();
  const values: number[] = [];
  for (let i = 0; i < count; i++) {
    const cell = await rows.nth(i).locator('td').nth(2).textContent();
    const value = parseMoney(cell);
    if (Number.isFinite(value)) values.push(value);
  }
  return values;
}

function assertNonDecreasing(values: number[], context: string): void {
  expect(values.length, `${context}: expected more than one point`).toBeGreaterThan(1);
  expect(values[0], `${context}: net deposits must start at or above zero`).toBeGreaterThanOrEqual(0);
  for (let i = 1; i < values.length; i++) {
    expect(
      values[i],
      `${context}: net deposits fell from ${values[i - 1]} to ${values[i]} at point ${i}`
    ).toBeGreaterThanOrEqual(values[i - 1] - 0.01);
  }
}

async function enableSpy(page: Page): Promise<void> {
  const panel = perfPanel(page);
  const opener = panel.getByRole('button', { name: /Compare|^SPY|^QQQ/ }).first();
  await opener.click();
  await panel.getByRole('option', { name: /^SPY/ }).first().click();
  const backdrop = opener.locator('xpath=..').locator(':scope > .fixed.inset-0.z-40');
  await backdrop.dispatchEvent('click');
  await expect(backdrop).toHaveCount(0, { timeout: 10_000 });
  await expect
    .poll(
      async () => ((await panel.getByText('Loading benchmark data...').count()) === 0 ? 'loaded' : 'loading'),
      { timeout: 90_000, message: 'benchmark compare request must settle' }
    )
    .toBe('loaded');
}

test.describe('Portfolio performance — real stack', () => {
  test.describe.configure({ timeout: 600_000 });

  test('net deposits never decrease in any period or variant, and SPY keeps the currency axis', async ({ page }) => {
    const consoleErrors: string[] = [];
    page.on('console', (msg) => {
      if (msg.type() === 'error') consoleErrors.push(msg.text());
    });
    page.on('pageerror', (err) => consoleErrors.push(String(err)));

    // Capture the payloads the chart itself receives (no duplicate requests).
    const payloads = new Map<string, Snapshot[]>();
    page.on('response', async (response) => {
      const url = response.url();
      if (!url.includes('/api/proxy/portfolio/performance') || url.includes('/compare')) return;
      if (!response.ok()) return;
      const period = new URL(url).searchParams.get('period') ?? '1Y';
      try {
        const body = await response.json();
        if (body?.success && Array.isArray(body.snapshots)) {
          payloads.set(period, body.snapshots as Snapshot[]);
        }
      } catch {
        // A non-JSON response is a product failure the assertions below will see.
      }
    });

    await mountChart(page);

    // The default 1Y request is enough to prove the served series.
    await expect.poll(() => payloads.has('1Y'), { timeout: 60_000 }).toBe(true);

    for (const { label, period } of PERIODS) {
      await selectPeriod(page, label);
      await expect.poll(() => payloads.has(period), { timeout: 60_000 }).toBe(true);

      const payload = payloads.get(period)!;
      const apiNd = payload.map((s) => Number(s.net_deposits));
      assertNonDecreasing(apiNd, `${label} payload`);

      const domNd = await netDepositsFromTable(page);
      assertNonDecreasing(domNd, `${label} rendered table`);

      // Trend renders the portfolio area and the net-deposit line.
      await expect(perfPanel(page).locator('.recharts-area-curve').first()).toBeVisible({
        timeout: 30_000,
      });
      expect(await perfPanel(page).locator('.recharts-line-curve').count()).toBeGreaterThanOrEqual(1);

      // Bar variant renders a rectangle per point for both series.
      await page.getByRole('button', { name: 'Bar', exact: true }).click();
      await expect(perfPanel(page).locator('.recharts-bar-rectangle').first()).toBeVisible({
        timeout: 30_000,
      });
      expect(await perfPanel(page).locator('.recharts-bar-rectangle').count()).toBeGreaterThan(
        payload.length
      );
      await page.getByRole('button', { name: 'Trend', exact: true }).click();
      await expect(perfPanel(page).locator('.recharts-area-curve').first()).toBeVisible({
        timeout: 30_000,
      });

      await page.waitForTimeout(800); // let the 450ms Recharts animation finish
      await perfPanel(page).screenshot({
        path: `e2e/evidence/net-deposits-${period}-trend.png`,
      });
    }

    // ── Comparison: dollar axis, not percentages ─────────────────────────────
    await selectPeriod(page, '1Y');
    await enableSpy(page);

    await expect(perfPanel(page).getByText('Indexed to 0%')).toHaveCount(0);
    await expect(dataTable(page).getByRole('columnheader', { name: 'Net deposits' })).toBeVisible();

    const yLabels = (await yAxisLabels(page).allTextContents())
      .map((t) => t.trim())
      .filter(Boolean);
    expect(yLabels.length).toBeGreaterThan(0);
    for (const label of yLabels) {
      expect(label, `Y axis must stay in currency units, got "${label}"`).not.toContain('%');
    }

    // The SPY column is a dollar value, not a percentage: same order of
    // magnitude as the portfolio value at the same row.
    const rows = dataTable(page).locator('tbody tr');
    const last = rows.nth((await rows.count()) - 1);
    const portfolioCell = await last.locator('td').nth(1).textContent();
    const spyCell = await last.locator('td').nth(3).textContent();
    expect(spyCell ?? '').not.toContain('%');
    expect(parseMoney(spyCell)).toBeGreaterThan(1000);
    expect(parseMoney(portfolioCell)).toBeGreaterThan(1000);

    const ndWithBenchmark = await netDepositsFromTable(page);
    assertNonDecreasing(ndWithBenchmark, '1Y with SPY rendered table');

    await perfPanel(page).screenshot({ path: 'e2e/evidence/net-deposits-1Y-with-spy.png' });

    expect(consoleErrors, `console errors:\n${consoleErrors.join('\n')}`).toEqual([]);
  });
});
