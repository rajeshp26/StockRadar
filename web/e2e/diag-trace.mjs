// Diagnostic: trace what the portfolio page actually requests and what fails.
// Logs all navigation + fetch URLs, console messages and page errors, then
// reports the final DOM state of the performance panel. Temp file.
import { chromium } from '@playwright/test';

const BASE = 'http://localhost:3000';

const browser = await chromium.launch();
const ctx = await browser.newContext({ storageState: 'e2e/.auth/user.json' });
const page = await ctx.newPage();

page.on('console', (msg) => {
    const t = msg.text();
    if (t.includes('[PERF]') || t.includes('error') || t.includes('401') || t.includes('failed')) {
        console.log(`[CONSOLE:${msg.type()}] ${t.slice(0, 300)}`);
    }
});
page.on('pageerror', (err) => console.log(`[PAGEERROR] ${String(err).slice(0, 300)}`));
page.on('request', (req) => {
    const u = req.url();
    if (u.includes('/api/') || u.includes('8001')) console.log(`[REQ] ${req.method()} ${u.slice(0, 150)}`);
});
page.on('response', (resp) => {
    const u = resp.url();
    if (u.includes('/api/') || u.includes('8001')) console.log(`[RES] ${resp.status()} ${u.slice(0, 150)}`);
});

await page.goto(`${BASE}/portfolio?tab=overview`, { waitUntil: 'domcontentloaded' });
await page.waitForTimeout(5000);

const state = await page.evaluate(() => {
    const panel = [...document.querySelectorAll('.glass-panel')].find((el) => el.textContent?.includes('Portfolio Performance'));
    if (!panel) return { found: false };
    const chart = panel.querySelector('.recharts-wrapper');
    const svg = panel.querySelector('svg');
    return {
        found: true,
        hasChart: !!chart,
        svgCount: svg ? panel.querySelectorAll('svg').length : 0,
        yTicks: panel.querySelectorAll('.recharts-yAxis .recharts-cartesian-axis-tick').length,
        areaPaths: panel.querySelectorAll('.recharts-area').length,
        panelText: panel.textContent?.slice(0, 120),
        url: location.href,
        cookie: document.cookie.slice(0, 80),
    };
});
console.log('\n[DOM]', JSON.stringify(state));

await browser.close();