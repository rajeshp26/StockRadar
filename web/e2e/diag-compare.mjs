import { chromium } from '@playwright/test';
import fs from 'fs';
import path from 'path';

const here = decodeURIComponent(path.dirname(new URL(import.meta.url).pathname)).replace(/^\/([A-Za-z]:)/, '$1');
const authFile = path.join(here, '.auth', 'user.json');

const mockAll = {
  success: true, period: 'ALL',
  snapshots: [
    { date: '2016-01-01', value: 30000, cost_basis: 30000, net_deposits: 0 },
    { date: '2018-01-01', value: 39000, cost_basis: 39000, net_deposits: 0 },
    { date: '2020-01-01', value: 48000, cost_basis: 48000, net_deposits: 0 },
    { date: '2022-01-01', value: 56000, cost_basis: 56000, net_deposits: 0 },
    { date: '2024-01-01', value: 63000, cost_basis: 61000, net_deposits: 2000 },
    { date: '2026-01-01', value: 80432.5, cost_basis: 61200, net_deposits: 0 },
  ],
  total_return: 50432.5, total_return_pct: 168.1, best_day: null, worst_day: null,
  data_source: 'diag-mock', data_quality_flag: 'OK', spike_detected: false,
};
const mockHeader = { status: 200, contentType: 'application/json', body: JSON.stringify(mockAll) };

async function dumpChart(useMock) {
  const browser = await chromium.launch({ headless: true });
  const page = await browser.newPage({ storageState: authFile, baseURL: 'http://localhost:3000' });
  const msgs = [];
  page.on('console', (m) => msgs.push(`[${m.type()}] ${m.text()}`));
  page.on('pageerror', (e) => msgs.push(`[PAGEERROR] ${e.message}`));
  if (useMock) {
    await page.route('**/api/proxy/portfolio/performance*', (route) => {
      const url = route.request().url();
      if (url.includes('compare')) {
        route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ success: true, period: '1Y', portfolio: [], benchmarks: [] }) });
      } else {
        route.fulfill(mockHeader);
      }
    });
  }
  await page.goto('/portfolio?tab=overview', { waitUntil: 'domcontentloaded' });
  await page.getByText('Portfolio Performance', { exact: true }).waitFor({ timeout: 30000 });
  await page.getByRole('button', { name: 'All Time', exact: true }).click();
  await page.waitForTimeout(3000);
  const info = await page.evaluate(() => {
    const wrapper = document.querySelector('.glass-panel');
    const panels = [...document.querySelectorAll('.glass-panel')].filter((p) => p.textContent.includes('Portfolio Performance'));
    const svg = panels[0]?.querySelector('svg');
    return {
      panelCount: panels.length,
      wrapper: panels[0] ? panels[0].querySelectorAll('.recharts-wrapper').length : -1,
      hasYClass: svg ? !!svg.querySelector('.yAxis') : false,
      gClasses: svg ? [...svg.querySelectorAll('g')].map((g) => g.getAttribute('class')).filter((c) => c && (c.includes('area') || c.includes('bar') || c.includes('yAxis') || c.includes('legend'))) : [],
      textCount: svg ? svg.querySelectorAll('text').length : -1,
      defs: svg ? svg.querySelectorAll('clipPath').length : -1,
      svgCount: document.querySelectorAll('svg.recharts-surface').length,
    };
  });
  console.log(JSON.stringify({ useMock, info, errors: msgs.filter((m) => m.startsWith('[error]') || m.startsWith('[warning]') || m.startsWith('[PAGEERROR]')).slice(0, 20) }, null, 1));
  await browser.close();
}

await dumpChart(false);
await dumpChart(true);