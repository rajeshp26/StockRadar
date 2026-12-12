import { test, expect, type Page } from '@playwright/test';
import {
  assertWatchlistReachable,
  gotoDashboardReady,
  readFixture,
  type FixtureManifest,
} from './fixture';

/**
 * Professional fixture-backed smoke journey.
 *
 * Every ID and expected count comes from the generated manifest, so this spec
 * can run against any isolated E2E profile. It also fails on real auth/proxy
 * errors (401/500) while ignoring the SSE stream's 429 rate-limit responses,
 * which are observed separately by the dashboard suite.
 */
test.describe('Fixture-backed authenticated journey', () => {
  let fixture: FixtureManifest;
  let badResponses: string[];

  function watchApiResponses(page: Page) {
    page.on('response', (response) => {
      const url = response.url();
      const isApi = url.includes('/api/proxy/') || url.includes('/api/auth/session');
      const isSse = url.includes('/watchlists/stream');
      if (isApi && !isSse && response.status() >= 400) {
        badResponses.push(`${response.status()} ${new URL(url).pathname}`);
      }
    });
  }

  test.beforeEach(async ({ page }) => {
    fixture = readFixture();
    badResponses = [];
    watchApiResponses(page);
  });

  test('default watchlist drives dashboard → analysis → dashboard', async ({ page }) => {
    // Fail closed if the manifest rows do not belong to this browser session.
    await assertWatchlistReachable(page, fixture.watchlists.default);

    await gotoDashboardReady(page);

    const cards = page.locator('a[href*="/analysis/"]');
    await expect(cards.first()).toBeVisible({ timeout: 20000 });
    await expect(cards).toHaveCount(fixture.watchlists.default.item_count, {
      timeout: 20000,
    });

    const href = await cards.first().getAttribute('href');
    expect(href).toMatch(/^\/analysis\/[A-Za-z0-9.]+/);
    const symbol = href!.split('/').filter(Boolean).pop()!;

    await cards.first().click();
    await expect(page).toHaveURL(new RegExp(`/analysis/${symbol}`));
    await expect(page.locator('h1', { hasText: symbol.toUpperCase() })).toBeVisible({
      timeout: 15000,
    });

    await page.goBack();
    await expect(page).toHaveURL(/\/dashboard$/);
    await expect(cards.first()).toBeVisible({ timeout: 20000 });

    expect(
      badResponses,
      'authenticated API calls must not return 4xx/5xx (SSE 429 excluded)',
    ).toEqual([]);
  });
});
