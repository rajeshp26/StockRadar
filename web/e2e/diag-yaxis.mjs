import { chromium } from '@playwright/test';
import fs from 'fs';
import path from 'path';

const here = decodeURIComponent(path.dirname(new URL(import.meta.url).pathname)).replace(/^\/([A-Za-z]:)/, '$1');
const authFile = path.join(here, '.auth', 'user.json');
const browser = await chromium.launch({ headless: true });
const page = await browser.newPage({ storageState: authFile, baseURL: 'http://localhost:3000' });
const consoleMsgs = [];
page.on('console', (m) => consoleMsgs.push(`[${m.type()}] ${m.text()}`));
page.on('pageerror', (e) => consoleMsgs.push(`[PAGEERROR] ${e.message}`));

await page.goto('/portfolio?tab=overview', { waitUntil: 'domcontentloaded' });
await page.getByText('Portfolio Performance', { exact: true }).waitFor({ timeout: 30000 });
await page.getByRole('button', { name: 'All Time', exact: true }).click();
await page.waitForTimeout(3500);

const apiPayload = await page.evaluate(async () => {
  const res = await fetch('/api/proxy/portfolio/performance?period=ALL', { credentials: 'include' });
  return { status: res.status, body: (await res.text()).slice(0, 1500) };
});

const panel = page.locator('.glass-panel', { hasText: 'Portfolio Performance' });
const wrapper = panel.locator('.recharts-wrapper');
const info = await page.evaluate((el) => {
  const svg = el.querySelector('svg');
  return {
    svgClasses: [...svg.classList],
    gClassList: [...svg.querySelectorAll('g')].map((g) => g.getAttribute('class')),
    allTexts: [...svg.querySelectorAll('text')].map((t) => `${t.getAttribute('class')} :: ${t.textContent}`),
    htmlHead: svg.outerHTML.slice(0, 4000),
  };
}, await wrapper.elementHandle());
console.log(JSON.stringify(info, null, 1));
console.log('API', JSON.stringify(apiPayload, null, 1));
console.log('CONSOLE', JSON.stringify(consoleMsgs, null, 1));
await browser.close();