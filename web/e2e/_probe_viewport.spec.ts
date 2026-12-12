import { test, expect } from '@playwright/test';

// FAST probe: where is the chart wrapper on mobile, and does scrolling mount it?
// Answers with DOM facts instead of another full-suite guess.
test.describe('probe', () => {
  for (const vp of [
    { name: 'mobile', width: 375, height: 812 },
    { name: 'desktop', width: 1280, height: 720 },
  ]) {
    test(`probe ${vp.name}`, async ({ page }) => {
      await page.setViewportSize({ width: vp.width, height: vp.height });
      await page.goto('/portfolio?tab=overview', { waitUntil: 'domcontentloaded' });
      await page.waitForTimeout(5000);

      const before = await page.evaluate(() => {
        const txt = document.body.innerText;
        return {
          hasHeading: txt.includes('Portfolio Performance'),
          lazyWrapper: document.querySelectorAll('.lg\\:col-span-2').length,
          scrollers: Array.from(document.querySelectorAll('*'))
            .filter((e) => e.scrollHeight > e.clientHeight + 50)
            .map((e) => `${e.tagName}.${(e.className || '').toString().slice(0, 40)} sh=${e.scrollHeight} ch=${e.clientHeight}`)
            .slice(0, 6),
          bodyH: document.body.scrollHeight,
          winH: window.innerHeight,
        };
      });
      console.log(`PROBE ${vp.name} BEFORE ` + JSON.stringify(before));

      // Try scrolling the tallest scroller AND the window.
      await page.evaluate(() => {
        window.scrollTo(0, document.body.scrollHeight);
        const all = Array.from(document.querySelectorAll('*')) as HTMLElement[];
        for (const e of all) {
          if (e.scrollHeight > e.clientHeight + 50) e.scrollTop = e.scrollHeight;
        }
      });
      await page.waitForTimeout(4000);

      const after = await page.evaluate(() => ({
        hasHeading: document.body.innerText.includes('Portfolio Performance'),
        lazyWrapper: document.querySelectorAll('.lg\\:col-span-2').length,
      }));
      console.log(`PROBE ${vp.name} AFTER  ` + JSON.stringify(after));
      expect(true).toBe(true);
    });
  }
});
