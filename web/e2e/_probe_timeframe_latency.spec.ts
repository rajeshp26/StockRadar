import { test, expect, type Page } from '@playwright/test';
import fs from 'fs';
import path from 'path';
import { ensurePerformanceChartMounted } from './helpers';

// Diagnostic probe: how long a timeframe switch takes on this stack, and what
// the chart shows during the transition. Read-only. Writes
// e2e/evidence/timeframe-latency.json.

const BENCHMARKS = ['SPY', 'QQQ'];
const SWITCHES: { label: string; period: string; firstLoad: boolean }[] = [
  { label: 'All Time', period: 'ALL', firstLoad: true },
  { label: 'YTD', period: 'YTD', firstLoad: true },
  { label: '1M', period: '1M', firstLoad: true },
  { label: 'All Time', period: 'ALL', firstLoad: false }, // repeat = cached
  { label: '1Y', period: '1Y', firstLoad: false }, // page default = cached
];

function panel(page: Page) {
  return page.locator('.glass-panel', { hasText: 'Portfolio Performance' });
}
function ticks(page: Page) {
  return panel(page).locator('.recharts-xAxis .recharts-cartesian-axis-tick-value');
}
async function twoFrames(page: Page) {
  await page.evaluate(
    () => new Promise<void>((r) => requestAnimationFrame(() => requestAnimationFrame(() => r())))
  );
}
async function enableBenchmarks(page: Page) {
  const p = panel(page);
  const opener = p.getByRole('button', { name: /Compare|^SPY|^QQQ/ }).first();
  await opener.click();
  for (const sym of BENCHMARKS) {
    await p.getByRole('button', { name: new RegExp(`^${sym}`) }).first().click();
  }
  // Scope the backdrop to this selector's own wrapper: the page also renders a
  // pointer-events-none watchlist overlay with the same utility classes.
  const backdrop = opener.locator('xpath=..').locator(':scope > .fixed.inset-0.z-40');
  // The glass panel's backdrop-filter makes `fixed` descendants relative to
  // the panel and clips them, so a viewport-coordinate click can be intercepted.
  // Dispatch the click to the real overlay element to exercise its onClick.
  await backdrop.dispatchEvent('click');
  await expect(backdrop).toHaveCount(0, { timeout: 10_000 });
}
async function apiTiming(page: Page, url: string): Promise<number> {
  const t0 = Date.now();
  const res = await page.request.get(url);
  const ms = Date.now() - t0;
  expect(res.ok()).toBe(true);
  await res.body();
  return ms;
}

test.describe('PROBE: timeframe switch latency', () => {
  test.describe.configure({ timeout: 600_000 });

  test('measure API and click-to-paint latency', async ({ page }) => {
    await page.goto('/portfolio?tab=overview', { waitUntil: 'domcontentloaded' });
    await ensurePerformanceChartMounted(page);

    // Fresh browser cache: measure each endpoint once via the proxy.
    const api: Record<string, any> = {};
    for (const period of ['1Y', 'YTD', 'ALL']) {
      const perf = await apiTiming(page, `/api/proxy/portfolio/performance?period=${period}`);
      const compare = await apiTiming(
        page,
        `/api/proxy/portfolio/performance/compare?period=${period}&benchmarks=${BENCHMARKS.join(',')}`
      );
      api[period] = { performance_ms: perf, compare_ms: compare };
      console.log(`API ${period}: performance=${perf}ms compare=${compare}ms`);
    }

    await enableBenchmarks(page);
    await expect
      .poll(
        async () => (await panel(page).getByText('Loading benchmark data...').count()) === 0,
        { timeout: 120_000 }
      )
      .toBe(true);

    const ui: any[] = [];
    for (const { label, period, firstLoad } of SWITCHES) {
      const button = page.getByRole('button', { name: label, exact: true });

      // Register the response waiter BEFORE the click.
      const compareUrl = (u: string) => {
        if (!u.includes('/performance/compare')) return false;
        try {
          return new URL(u).searchParams.get('period') === period;
        } catch {
          return false;
        }
      };
      const perfUrl = (u: string) => {
        if (!u.includes('/portfolio/performance')) return false;
        if (u.includes('compare')) return false;
        try {
          return new URL(u).searchParams.get('period') === period;
        } catch {
          return false;
        }
      };
      const respWaiter = firstLoad
        ? Promise.all([
            page.waitForResponse((r) => perfUrl(r.url()), { timeout: 120_000 }),
            page.waitForResponse((r) => compareUrl(r.url()), { timeout: 120_000 }),
          ])
        : Promise.resolve([]);

      const t0 = Date.now();
      await button.click();
      await expect(button).toHaveClass(/active/);
      const clickToActive = Date.now() - t0;

      // What the chart shows immediately (previous period's data under the
      // NEW period's axis config while the fetch is in flight).
      await twoFrames(page);
      const immediateTicks = (await ticks(page).allTextContents()).map((t) => t.trim());
      const immediateMs = Date.now() - t0;

      if (firstLoad) {
        const responses = (await respWaiter) as any[];
        for (const r of responses) await r.finished();
      }
      const clickToResponse = Date.now() - t0;

      // Let React apply the response and paint.
      await twoFrames(page);
      await page.waitForTimeout(50);
      const finalTicks = (await ticks(page).allTextContents()).map((t) => t.trim());
      const clickToPaint = Date.now() - t0;

      ui.push({
        label,
        period,
        cached: !firstLoad,
        clickToActive_ms: clickToActive,
        clickToResponse_ms: clickToResponse,
        clickToPaint_ms: clickToPaint,
        immediateTicks,
        finalTicks,
        immediateMs,
      });
      console.log(
        `${label}${firstLoad ? '' : ' (cached)'}: active=${clickToActive}ms ` +
          `response=${clickToResponse}ms paint=${clickToPaint}ms`
      );
      console.log(`  immediate: ${immediateTicks.join(' | ')}`);
      console.log(`  final:     ${finalTicks.join(' | ')}`);
      await panel(page).screenshot({
        path: `e2e/evidence/latency-${period}${firstLoad ? '' : '-cached'}.png`,
      });
    }

    const report = { measured_at: new Date().toISOString(), api, ui };
    const dir = path.join(__dirname, 'evidence');
    fs.mkdirSync(dir, { recursive: true });
    fs.writeFileSync(path.join(dir, 'timeframe-latency.json'), JSON.stringify(report, null, 2));
    console.log(JSON.stringify(report, null, 2));
  });
});
