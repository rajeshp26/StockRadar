import { test, expect } from '@playwright/test';

// What does the chart's OWN data request do on mobile vs desktop?
// Distinguishes: still loading / errored / returned but not rendered.
test.describe('probe perf request', () => {
  for (const vp of [
    { name: 'mobile', width: 375, height: 812 },
    { name: 'desktop', width: 1280, height: 720 },
  ]) {
    test(`perf request ${vp.name}`, async ({ page }) => {
      await page.setViewportSize({ width: vp.width, height: vp.height });

      const net: string[] = [];
      page.on('response', (r) => {
        const u = r.url();
        if (u.includes('/portfolio/performance')) net.push(`${r.status()} ${u.split('?')[0]}`);
      });
      page.on('requestfailed', (r) => {
        if (r.url().includes('/portfolio/performance')) net.push(`FAILED ${r.failure()?.errorText}`);
      });

      await page.goto('/portfolio?tab=overview', { waitUntil: 'domcontentloaded' });
      await page.evaluate(() => {
        window.scrollTo(0, document.body.scrollHeight);
        const all = Array.from(document.querySelectorAll('*')) as HTMLElement[];
        for (const e of all) if (e.scrollHeight > e.clientHeight + 50) e.scrollTop = e.scrollHeight;
      });
      await page.waitForTimeout(15000);

      const state = await page.evaluate(() => {
        const t = document.body.innerText;
        return {
          loading: t.includes('Loading benchmark'),
          failed: t.includes('Failed to load benchmark'),
          unable: t.includes('Unable to load performance'),
          needTwo: t.includes('Need at least 2 data points'),
          allZero: t.includes('All portfolio values are zero'),
          hasHeading: t.includes('Portfolio Performance'),
        };
      });
      console.log(`PROBE ${vp.name} state=` + JSON.stringify(state));
      console.log(`PROBE ${vp.name} net=` + JSON.stringify(net));
      expect(true).toBe(true);
    });
  }
});
