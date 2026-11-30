import { test, expect } from '@playwright/test';
import { ensurePerformanceChartMounted } from './helpers';

// User-visible timing: how long does a period switch take on the real stack?
// Measures the compare/performance request duration for each period by driving
// the actual timeline control the user clicks.
test.describe('period switch timing (real stack)', () => {
  test.describe.configure({ timeout: 300_000 });

  test('records per-period request time', async ({ page }) => {
    const timings: { url: string; ms: number; bytes: number }[] = [];
    const starts = new Map<string, number>();

    page.on('request', (r) => {
      if (r.url().includes('/portfolio/performance')) starts.set(r.url(), Date.now());
    });
    page.on('response', async (r) => {
      const u = r.url();
      if (!u.includes('/portfolio/performance')) return;
      const t0 = starts.get(u);
      if (!t0) return;
      let bytes = 0;
      try {
        bytes = ((await r.text()) || '').length;
      } catch {
        /* ignore */
      }
      timings.push({
        url: (u.split('/api/proxy')[1] || u).split('?')[1] || u,
        ms: Date.now() - t0,
        bytes,
      });
    });

    await page.goto('/portfolio?tab=overview', { waitUntil: 'domcontentloaded' });
    await ensurePerformanceChartMounted(page);
    await page.waitForTimeout(6000);

    for (const label of ['1M', 'YTD', '1Y', '5Y', 'ALL']) {
      const ctrl = page.getByRole('button', { name: label, exact: true }).first();
      if ((await ctrl.count()) === 0) {
        console.log(`PROBE no control for ${label}`);
        continue;
      }
      await ctrl.click();
      await page.waitForTimeout(4000);
    }

    console.log('PROBE timings = ' + JSON.stringify(timings, null, 1));
    expect(timings.length).toBeGreaterThan(0);
  });
});
