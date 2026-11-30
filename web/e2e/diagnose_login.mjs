import { chromium } from '@playwright/test';

const baseURL = process.env.E2E_BASE_URL || 'http://localhost:3100';
const browser = await chromium.launch({ headless: true });
const page = await browser.newPage({ baseURL });

page.on('console', (msg) => {
  const text = msg.text();
  if (text.startsWith('[LoginForm]') || text.startsWith('[E2E]') || text.startsWith('[Auth')) {
    console.log('CONSOLE=' + text);
  }
});
page.on('pageerror', (error) => {
  console.log('PAGEERROR=' + error.message);
});
page.on('request', (request) => {
  const url = request.url();
  if (url.includes('/auth/v1/token')) {
    const parsed = new URL(url);
    console.log('AUTH_TOKEN_REQUEST=' + request.method() + ' ' + parsed.origin + parsed.pathname);
  }
});
page.on('requestfailed', (request) => {
  const parsed = new URL(request.url());
  console.log(
    'REQUEST_FAILED=' + String(request.failure()?.errorText || 'unknown') +
    ' ' + parsed.origin + parsed.pathname
  );
});
page.on('response', (response) => {
  const url = response.url();
  if (url.includes('/auth/v1/token') || url.includes('/api/auth/session')) {
    console.log('RESPONSE=' + response.status() + ' ' + new URL(url).pathname);
  }
});

try {
  await page.goto(baseURL + '/login', { waitUntil: 'domcontentloaded', timeout: 30000 });
  await page.waitForSelector('#email', { timeout: 15000 });
  await page.waitForTimeout(3000);
  const fetchProbe = await page.evaluate(async () => {
    const targets = [
      ['SAME_ORIGIN', '/login'],
      ['GATEWAY_AUTH', '/auth/v1/health'],
      ['GATEWAY_REST', '/rest/v1/'],
    ];
    const results = [];
    for (const [name, url] of targets) {
      try {
        const response = await fetch(url);
        results.push(name + '=OK_' + response.status);
      } catch (error) {
        results.push(name + '=ERR_' + String(error?.name || 'Error'));
      }
    }
    return results;
  });
  console.log('FETCH_PROBE=' + fetchProbe.join(' | '));
  await page.evaluate(() => {
    window.__submitCount = 0;
    document.querySelector('form')?.addEventListener('submit', () => {
      window.__submitCount += 1;
    });
  });
  await page.fill('#email', process.env.E2E_TEST_EMAIL || '');
  await page.fill('#password', process.env.E2E_TEST_PASSWORD || '');
  console.log('EMAIL_LEN=' + (process.env.E2E_TEST_EMAIL || '').length);
  console.log('PASSWORD_LEN=' + (process.env.E2E_TEST_PASSWORD || '').length);
  await page.click('button[type="submit"]');
  await page.waitForTimeout(8000);
  console.log('SUBMIT_COUNT=' + String(await page.evaluate(() => window.__submitCount)));
  console.log('FINAL_PATH=' + new URL(page.url()).pathname);
  const messages = await page.locator('[data-slot="form-message"], [role="alert"], .text-rose-400').allTextContents();
  console.log('FORM_MESSAGES=' + messages.join(' | '));
} finally {
  await browser.close();
}
