import { test, expect } from '@playwright/test';

// Geometry of the lazy wrapper on mobile: is it on-screen after scrolling,
// and did the observer ever fire?
test('probe lazy wrapper geometry', async ({ page }) => {
  await page.setViewportSize({ width: 375, height: 812 });
  await page.goto('/portfolio?tab=overview', { waitUntil: 'domcontentloaded' });
  await page.waitForTimeout(6000);

  const geo = async (tag: string) => {
    const g = await page.evaluate(() => {
      const w = document.querySelector('.lg\\:col-span-2') as HTMLElement | null;
      const scroller = document.documentElement;
      return {
        wrapperFound: !!w,
        rect: w
          ? {
              top: Math.round(w.getBoundingClientRect().top),
              bottom: Math.round(w.getBoundingClientRect().bottom),
              height: Math.round(w.getBoundingClientRect().height),
            }
          : null,
        scrollTop: scroller.scrollTop,
        winH: window.innerHeight,
        hasChartPanel: document.body.innerText.includes('Portfolio Performance'),
        innerDivs: w ? w.querySelectorAll('div').length : 0,
      };
    });
    console.log(`PROBE ${tag} ` + JSON.stringify(g));
  };

  await geo('initial');

  // Scroll progressively through the whole document.
  const bodyH = await page.evaluate(() => document.body.scrollHeight);
  for (let y = 0; y <= bodyH; y += 300) {
    await page.evaluate((v) => window.scrollTo(0, v), y);
    await page.waitForTimeout(300);
  }
  await geo('after-scan');
  expect(true).toBe(true);
});
