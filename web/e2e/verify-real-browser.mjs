// verify-real-browser.mjs — open the REAL app (no route mocks) with the REAL
// e2e session; capture EVERY request/response the frontend makes against the
// performance API (through the Next proxy), plus rendered tick labels.
import { chromium } from '@playwright/test';
import fs from 'fs';
import path from 'path';

const WEB = 'C:/Project/StockerPro/StockerPro/web';
const AUTH = path.join(WEB, 'e2e', '.auth', 'user.json');
const BASE = 'http://localhost:3000';

const MONTH_RE = /^(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)$/;
const YEAR_RE = /^20\d\d$/;

const browser = await chromium.launch({ headless: true });
const context = await browser.newContext({
  storageState: AUTH,
  viewport: { width: 1280, height: 720 },
});
const page = await context.newPage();

const attempted = [];   // every request the frontend actually made
const responded = [];   // every response (status + content-type) for those URLs
const failed = [];      // requestfailures
const consoleMsgs = []; // all console messages (non-debug)

page.on('request', (req) => {
  const url = req.url();
  if (url.includes('portfolio') || url.includes('proxy')) attempted.push(`${req.method()} ${url}`);
});
page.on('response', (resp) => {
  const url = resp.url();
  if (url.includes('portfolio') || url.includes('proxy')) {
    responded.push({ status: resp.status(), ct: resp.headers()['content-type'] ?? '', url });
  }
});
page.on('requestfailed', (req) => {
  const url = req.url();
  if (url.includes('portfolio') || url.includes('proxy')) failed.push(`${url} -> ${req.failure()?.errorText}`);
});
page.on('console', (msg) => {
  if (msg.type() !== 'debug') consoleMsgs.push(`[${msg.type()}] ${msg.text().slice(0, 300)}`);
});

const tickPanel = () =>
  page
    .locator('.glass-panel', { hasText: 'Portfolio Performance' })
    .locator('.recharts-xAxis .recharts-cartesian-axis-tick-value');

async function waitLabels(timeout = 15000) {
  const t0 = Date.now();
  while (Date.now() - t0 < timeout) {
    const texts = (await tickPanel().allTextContents()).map((t) => t.trim()).filter(Boolean);
    if (texts.length > 0) return texts;
    await page.waitForTimeout(250);
  }
  return [];
}

await page.goto(`${BASE}/portfolio?tab=overview`, { waitUntil: 'domcontentloaded' });
await page.getByText('Portfolio Performance', { exact: true }).waitFor({ timeout: 30000 });
await page.waitForTimeout(2500); // let the initial 1Y fetch land
console.log('=== REAL app loaded (no mocks). Clicking each period tab ===\n');

for (const label of ['1D', '1W', 'YTD', '1Y', 'All Time']) {
  const attemptedBefore = attempted.length;
  const respondedBefore = responded.length;
  const btn = page.getByRole('button', { name: label, exact: true });
  await btn.waitFor({ timeout: 10000 });
  await btn.click();
  await page.waitForTimeout(3000); // give fetch + re-render time
  const texts = await waitLabels();
  const newAttempts = attempted.slice(attemptedBefore);
  const newResponses = responded.slice(respondedBefore);
  const hasMonthRepeats = texts.some((t) => MONTH_RE.test(t));
  console.log(`[${label}]`);
  console.log(`   rendered ticks (${texts.length}): ${JSON.stringify(texts)}`);
  console.log(`   month-label present: ${hasMonthRepeats}  all-year: ${texts.every((t) => YEAR_RE.test(t))}`);
  if (newAttempts.length === 0) {
    console.log(`   !! NO new requests fired after clicking ${label}`);
  } else {
    for (const a of newAttempts) console.log(`   request: ${a}`);
    for (const r of newResponses) console.log(`   response: ${r.status} ${r.ct} ${r.url}`);
  }
  if (label === 'All Time') {
    await page.locator('.glass-panel', { hasText: 'Portfolio Performance' }).screenshot({
      path: path.join('C:/Users/rajes/AppData/Local/Temp/opencode', 'real-ALL.png'),
    });
  }
  console.log('');
}

console.log('=== ALL portfolio/proxy requests this session ===');
for (const a of attempted) console.log(`  ${a}`);
console.log('=== ALL portfolio/proxy responses this session ===');
for (const r of responded) console.log(`  ${r.status} ${r.ct} ${r.url}`);
console.log('=== Request failures ===');
for (const f of failed) console.log(`  ${f}`);
console.log('=== Console messages ===');
for (const c of consoleMsgs) console.log(`  ${c}`);

fs.writeFileSync(
  path.join('C:/Users/rajes/AppData/Local/Temp/opencode', 'verify-real-browser.out.json'),
  JSON.stringify({ attempted, responded, failed, consoleMsgs }, null, 2)
);

await browser.close();