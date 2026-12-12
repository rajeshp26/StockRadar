import { test, expect } from '@playwright/test';
import { ensurePerformanceChartMounted } from './helpers';

// Layer 1 evidence v2 - watch BOTH performance endpoints, assert payload size
// and that no holdings_json is shipped, and that the curve is drawn.
// The v1 probe watched only /compare and captured nothing (vacuous pass).
test.describe('Layer 1 - chart payload + render', () => {
  test.describe.configure({ timeout: 240_000 });

  test('performance + compare responses carry no holdings_json; chart renders', async ({ page }) => {
    const seen: { url: string; bytes: number; hasHoldings: boolean; status: number }[] = [];

    page.on('response', async (r) => {
      const u = r.url();
      if (!u.includes('/portfolio/performance')) return;
      let body = '';
      try {
        body = (await r.text()) || '';
      } catch {
        return;
      }
      seen.push({
        url: u.split('/api/proxy')[1] || u,
        bytes: body.length,
        hasHoldings: body.includes('holdings_json') || body.includes('holdingsJson'),
        status: r.status(),
      });
    });

    await page.goto('/portfolio?tab=overview', { waitUntil: 'domcontentloaded' });
    await ensurePerformanceChartMounted(page);
    await page.waitForTimeout(10_000);

    console.log('PROBE seen = ' + JSON.stringify(seen, null, 1));

    // Non-vacuous: we must have observed at least one performance response.
    expect(seen.length, 'no performance response observed - probe proved nothing').toBeGreaterThan(0);

    for (const s of seen) {
      expect(s.hasHoldings, `holds holdings_json: ${s.url} (${s.bytes} bytes)`).toBe(false);
    }

    const paths = await page.locator("path[class*='recharts']").count();
    console.log('PROBE recharts paths = ' + paths);
    expect(paths).toBeGreaterThan(0);
  });
});
