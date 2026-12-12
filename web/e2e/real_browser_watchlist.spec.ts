import { test, expect, type Page } from '@playwright/test';
import {
  assertActiveWatchlist,
  assertWatchlistReachable,
  gotoDashboardReady,
  readFixture,
} from './fixture';

/**
 * Real-browser acceptance checks for the authenticated stack.
 * No mocks: login goes through the Next session route and every watchlist,
 * portfolio and analysis request traverses the real BFF proxy to the backend.
 */
function attachDiagnostics(page: Page) {
  const consoleErrors: string[] = [];
  const badApiResponses: string[] = [];
  const sse429Responses: string[] = [];
  page.on('console', (message) => {
    if (message.type() === 'error') consoleErrors.push(message.text());
  });
  page.on('pageerror', (error) => consoleErrors.push(String(error)));
  page.on('response', (response) => {
    const url = response.url();
    if (!url.includes('/api/proxy/') && !url.includes('/api/auth/session')) return;
    if (response.status() === 429 && url.includes('/watchlists/stream')) {
      sse429Responses.push(new URL(url).pathname);
      return;
    }
    if (response.status() >= 400) {
      badApiResponses.push(`${response.status()} ${new URL(url).pathname}`);
    }
  });
  return { consoleErrors, badApiResponses, sse429Responses };
}

function expectClean(r: ReturnType<typeof attachDiagnostics>) {
  expect(r.badApiResponses, 'authenticated API calls must not return 4xx/5xx').toEqual([]);
  // The proxy's SSE tier allows 3 connections/minute (web/src/lib/rate-limit.ts:25,199).
  // A browser logs that resource 429 generically; only excuse it when a real SSE
  // 429 was observed. Any other 429 is already in badApiResponses and still fails.
  const unexpectedConsoleErrors = r.consoleErrors.filter(
    (message) => !(message.includes('429') && r.sse429Responses.length > 0),
  );
  expect(unexpectedConsoleErrors, 'browser console must be clean').toEqual([]);
}

async function freshLogin(page: Page) {
  const email = process.env.E2E_TEST_EMAIL;
  const password = process.env.E2E_TEST_PASSWORD;
  // Hard precondition: a skip would count as green in the summary. Credentials
  // must be injected by the runner before the suite starts (BLOCKED otherwise).
  if (!email || !password) {
    throw new Error('[E2E] BLOCKED: real-browser login requires injected E2E credentials');
  }

  await page.goto('/login', { waitUntil: 'domcontentloaded' });
  for (let attempt = 1; attempt <= 3; attempt++) {
    await page.fill('#email', email);
    await page.fill('#password', password);
    await page.click('button[type="submit"]');
    try {
      await page.waitForURL((url) => !url.pathname.includes('/login'), { timeout: 15000 });
      return;
    } catch {
      if (attempt === 3) throw new Error('real-browser login never left /login after 3 attempts');
      await page.waitForTimeout(1500);
    }
  }
}

test.describe('Real-browser authenticated checks', () => {
  test('RB-01 fresh login reaches a loaded watchlist dashboard', async ({ browser }) => {
    const baseURL = (test.info().project.use.baseURL as string | undefined) ?? 'http://127.0.0.1:3100';
    const context = await browser.newContext({ baseURL, viewport: { width: 1280, height: 720 } });
    try {
      const page = await context.newPage();
      const diag = attachDiagnostics(page);
      await freshLogin(page);

      await expect(page.locator('button[aria-haspopup="listbox"]')).toBeVisible({ timeout: 20000 });
      await expect(page.locator('a[href*="/analysis/"]').first()).toBeVisible({ timeout: 20000 });
      await expect(page).toHaveURL(/\/dashboard$/);
      expectClean(diag);
    } finally {
      await context.close();
    }
  });

  test('RB-02 seeded watchlist renders its exact row count and switcher', async ({ page }) => {
    const diag = attachDiagnostics(page);
    const fixture = readFixture();
    const seeded = fixture.watchlists.default;

    // Identity first: the API must prove this session owns the manifest rows,
    // and the UI must be showing that same watchlist before counting anything.
    const structure = await assertWatchlistReachable(page, seeded);
    expect(
      structure.stocks.length,
      'manifest and authenticated watchlist structure must agree',
    ).toBe(seeded.item_count);

    await gotoDashboardReady(page);
    await assertActiveWatchlist(page, seeded);

    // Production DOM binds rows to /analysis/<symbol> anchors; no test-only
    // data-testid exists in the unmodified application.
    const cards = page.locator('a[href*="/analysis/"]');
    await expect(cards).toHaveCount(seeded.item_count, { timeout: 20000 });

    const switcher = page.locator('button[aria-haspopup="listbox"]');
    await switcher.click();
    await expect(page.locator('[role="option"]').first()).toBeVisible({ timeout: 5000 });
    await expect(page.locator('button', { hasText: 'Create New Watchlist' })).toBeVisible();
    expectClean(diag);
  });

  test('RB-03 portfolio and analysis routes load without proxy errors', async ({ page }) => {
    const diag = attachDiagnostics(page);

    await page.goto('/portfolio', { waitUntil: 'domcontentloaded' });
    await expect(
      page.getByRole('heading', { name: 'Portfolio', level: 2 }),
    ).toBeVisible({ timeout: 20000 });

    await page.goto('/analysis/AAPL', { waitUntil: 'domcontentloaded' });
    await expect(page.getByRole('heading', { name: 'AAPL' })).toBeVisible({ timeout: 20000 });
    expectClean(diag);
  });

  test('RB-04 mobile viewport keeps the watchlist usable without horizontal overflow', async ({ page }) => {
    const diag = attachDiagnostics(page);
    await page.setViewportSize({ width: 375, height: 812 });
    await gotoDashboardReady(page);

    await expect(page.locator('button[aria-haspopup="listbox"]')).toBeVisible({ timeout: 20000 });
    await expect(page.locator('a[href*="/analysis/"]').first()).toBeVisible({ timeout: 20000 });
    const overflow = await page.evaluate(
      () => document.documentElement.scrollWidth - window.innerWidth,
    );
    expect(overflow, 'no horizontal overflow at 375px').toBeLessThanOrEqual(1);
    expectClean(diag);
  });
});
