// Diagnostic: dump live /performance snapshots for each period through the
// proxied API from inside a logged-in page context (in-browser fetch carries
// the session cookie). Prints compact rows + spike/delta analysis so the
// reported Sep20->Sep21 anomaly and the All Time history can be compared
// across periods. Temp file.
import { chromium } from '@playwright/test';

const BASE = 'http://localhost:3000';
const PERIODS = ['1Y', 'YTD', 'ALL'];

const browser = await chromium.launch();
const ctx = await browser.newContext({ storageState: 'e2e/.auth/user.json' });
const page = await ctx.newPage();
await page.goto(`${BASE}/portfolio?tab=overview`, { waitUntil: 'domcontentloaded' });
await page.waitForTimeout(1500);

for (const period of PERIODS) {
    const result = await page.evaluate(async (p) => {
        const resp = await fetch(`/api/proxy/portfolio/performance?period=${p}`);
        const body = await resp.json();
        const snaps = body.snapshots ?? [];
        let max = snaps[0];
        for (const s of snaps) if (s.value > max.value) max = s;
        let bd = -Infinity, bl = null;
        for (let i = 1; i < snaps.length; i++) {
            const d = snaps[i].value - snaps[i - 1].value;
            if (d > bd) { bd = d; bl = { from: snaps[i - 1], to: snaps[i] }; }
        }
        return {
            status: resp.status,
            success: body.success,
            data_source: body.data_source,
            data_quality_flag: body.data_quality_flag,
            spike_detected: body.spike_detected,
            locf_count: body.locf_count,
            total_return_pct: body.total_return_pct,
            count: snaps.length,
            first: snaps[0],
            last2: snaps.slice(-2),
            max,
            biggestUp: bl,
        };
    }, period);
    console.log(`\n=== ${period} === ${JSON.stringify(result)}`);
}

await browser.close();