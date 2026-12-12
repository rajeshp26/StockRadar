import { test, expect } from '@playwright/test';

// Does the h3 render as "Portfolio Performance" or "PORTFOLIO PERFORMANCE"?
test('probe heading text', async ({ page }) => {
  await page.setViewportSize({ width: 375, height: 812 });
  await page.goto('/portfolio?tab=overview', { waitUntil: 'domcontentloaded' });
  await page.evaluate(() => {
    window.scrollTo(0, document.body.scrollHeight);
    const all = Array.from(document.querySelectorAll('*')) as HTMLElement[];
    for (const e of all) if (e.scrollHeight > e.clientHeight + 50) e.scrollTop = e.scrollHeight;
  });
  await page.waitForTimeout(5000);

  const info = await page.evaluate(() => {
    const h3s = Array.from(document.querySelectorAll('h3')).map((h) => ({
      textContent: JSON.stringify(h.textContent),
      innerText: JSON.stringify((h as HTMLElement).innerText),
      transform: getComputedStyle(h).textTransform,
      className: h.className.slice(0, 50),
    }));
    return { h3s, panels: document.querySelectorAll('.glass-panel').length };
  });
  console.log('PROBE ' + JSON.stringify(info, null, 1));

  for (const sel of [
    "text=Portfolio Performance",
    "text=PORTFOLIO PERFORMANCE",
    "h3:has-text('Portfolio Performance')",
  ]) {
    console.log(`PROBE count(${sel}) = ${await page.locator(sel).count()}`);
  }
  expect(true).toBe(true);
});
