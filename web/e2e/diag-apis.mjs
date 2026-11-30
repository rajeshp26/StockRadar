// Diagnostic: capture the real /performance API responses the app consumes
// for 1Y / YTD / ALL and persist each payload to e2e/evidence/ so the reported
// Sep20->Sep21 spike and the All Time history can be analyzed precisely.
// Selects each period via the chart's own period buttons so the request the
// app makes is captured verbatim. Temp file.
import { chromium } from '@playwright/test';
import { mkdirSync, writeFileSync } from 'node:fs';

const BASE = 'http://localhost:3000';

mkdirSync('e2e/evidence', { recursive: true });

const browser = await chromium.launch();
const ctx = await browser.newContext({ storageState: 'e2e/.auth/user.json' });
const page = await ctx.newPage();

const bodies = new Map();
page.on('response', async (resp) => {
    const url = resp.url();
    if (url.includes('/api/proxy/portfolio/performance') && resp.status() === 200) {
        try {
            const period = new URL(url).searchParams.get('period');
            bodies.set(period, await resp.json());
            console.log(`[CAPTURED] ${resp.status()} ${url}`);
        } catch { /* ignore */ }
    }
});

await page.goto(`${BASE}/portfolio?tab=overview`, { waitUntil: 'domcontentloaded' });
await page.getByText('Portfolio Performance', { exact: true }).waitFor({ timeout: 30000 });
await page.waitForTimeout(2000);

// The toggle uses capitalized period labels; click each in turn.
for (const label of ['1Y', 'YTD', 'All Time']) {
    const per = label === 'All Time' ? 'ALL' : label;
    try {
        await page.getByRole('button', { name: label, exact: true }).click();
        await page.waitForTimeout(2500);
    } catch (e) {
        console.log(`[CLICK-FAIL] ${label}: ${String(e).slice(0, 120)}`);
    }
}

for (const [period, body] of bodies) {
    const snaps = body.snapshots ?? [];
    writeFileSync(`e2e/evidence/perf-${period}.json`, JSON.stringify(body, null, 2));
    let max = snaps[0];
    for (const s of snaps) if (s.value > max.value) max = s;
    let bd = -Infinity, bl = null;
    for (let i = 1; i < snaps.length; i++) {
        const d = snaps[i].value - snaps[i - 1].value;
        if (d > bd) { bd = d; bl = { from: snaps[i - 1], to: snaps[i] }; }
    }
    console.log(`\n[${period}] success=${body.success} source=${body.data_source} quality=${body.data_quality_flag} spike=${body.spike_detected} locf=${body.locf_count} ret=${body.total_return_pct} rows=${snaps.length}`);
    console.log('  first3:', JSON.stringify(snaps.slice(0, 3)));
    console.log('  last4:', JSON.stringify(snaps.slice(-4)));
    console.log('  max:', JSON.stringify(max));
    console.log('  biggestUp:', JSON.stringify(bl));
}

await browser.close();