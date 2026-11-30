// diag-root.mjs — comprehensive console/pageerror capture + page-wide svg census
// Root-cause probe: does recharts throw silently while rendering the portfolio chart?
import { chromium } from '@playwright/test';
import path from 'path';

const here = decodeURIComponent(path.dirname(new URL(import.meta.url).pathname)).replace(/^\/([A-Za-z]:)/, '$1');
const authFile = path.join(here, '.auth', 'user.json');
const BASE = process.env.E2E_BASE_URL || 'http://localhost:3000';

const browser = await chromium.launch();
const ctx = await browser.newContext({ storageState: authFile });
const page = await ctx.newPage();

const consoleMsgs = [];
const pageErrors = [];
page.on('console', (msg) => {
    if (['error', 'warning'].includes(msg.type())) consoleMsgs.push(`[console.${msg.type()}] ${msg.text()}`);
});
page.on('pageerror', (err) => pageErrors.push(`[pageerror] ${err.message}`));

await page.goto(BASE + '/portfolio?tab=overview', { waitUntil: 'domcontentloaded' });
await page.getByText('Portfolio Performance', { exact: true }).waitFor({ timeout: 30000 });
await page.waitForTimeout(2500);

function census() {
    return page.evaluate(() => {
        const svgs = [...document.querySelectorAll('svg.recharts-surface')];
        return {
            pageSvgCount: svgs.length,
            panels: [...document.querySelectorAll('.glass-panel')].map((p, i) => {
                const svg = p.querySelector('svg.recharts-surface');
                if (!svg) return { i, noSvg: true, hasChart: !!p.textContent?.match(/portfolio|performance|allocation|donut/i) };
                return {
                    i,
                    w: svg.getAttribute('width'),
                    h: svg.getAttribute('height'),
                    textCount: svg.querySelectorAll('text').length,
                    xTicks: svg.querySelectorAll('.recharts-xAxis text').length,
                    yTicks: svg.querySelectorAll('.recharts-yAxis text').length,
                    hasYAxisGroup: !!svg.querySelector('.recharts-yAxis'),
                    areaPaths: svg.querySelectorAll('.recharts-area path').length,
                    barRects: svg.querySelectorAll('.recharts-bar-rectangle').length,
                    linePaths: svg.querySelectorAll('.recharts-line path').length,
                    legendItems: svg.querySelectorAll('.recharts-legend-item').length,
                    gClasses: [...svg.querySelectorAll('g')].map((g) => g.getAttribute('class')).filter(Boolean),
                };
            }),
        };
    });
}

console.log('=== AFTER LOAD (default 1Y) ===');
console.log(JSON.stringify(await census(), null, 1));

// click All Time
const allTime = page.locator('button', { hasText: 'All Time' });
if (await allTime.count()) {
    await allTime.click();
    await page.waitForTimeout(2500);
    console.log('=== AFTER All Time click ===');
    console.log(JSON.stringify(await census(), null, 1));
} else {
    console.log('All Time button not found. Buttons:', await page.locator('button').allTextContents());
}

console.log('=== CONSOLE (errors/warnings) ===');
console.log(JSON.stringify(consoleMsgs, null, 1));
console.log('=== PAGE ERRORS ===');
console.log(JSON.stringify(pageErrors, null, 1));

await browser.close();