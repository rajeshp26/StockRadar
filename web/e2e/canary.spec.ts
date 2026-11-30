import { test, expect } from '@playwright/test';
import { gotoDashboardReady } from './fixture';

/**
 * Production canary: read-only, one authenticated request path, no writes.
 *
 * The full suite belongs on preview/staging with a disposable fixture. Only
 * this spec is allowed against production, via E2E_ENVIRONMENT=production and
 * E2E_CANARY=1. It asserts the user-visible dashboard contract and nothing
 * else, so a canary failure means "production auth/proxy is broken", not
 * "fixture data drifted".
 */
test.describe('Production canary (read-only)', () => {
  test('authenticated dashboard renders watchlist cards', async ({ page }) => {
    await gotoDashboardReady(page);
    await expect(page.locator('a[href*="/analysis/"]').first()).toBeVisible({
      timeout: 20000,
    });
  });
});
