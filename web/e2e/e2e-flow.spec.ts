import { test, expect, type Page } from '@playwright/test';
import { assertActiveWatchlist, readFixture } from './fixture';

function attachApiDiagnostics(page: Page) {
  const failures: string[] = [];
  page.on('response', (response) => {
    const url = response.url();
    if (!url.includes('/api/proxy/') && !url.includes('/api/auth/session')) return;
    if (response.status() >= 400) {
      failures.push(`${response.status()} ${new URL(url).pathname}`);
    }
  });
  return failures;
}

async function waitForWatchlistCards(page: Page, failures: string[]) {
  // Production DOM: each watchlist row is an anchor to /analysis/<symbol>.
  // No test-only data-testid is present in the unmodified application.
  const cards = page.locator('a[href*="/analysis/"]');
  try {
    await expect(cards.first()).toBeVisible({ timeout: 15000 });
  } catch (error) {
    const failedState = await page.getByRole('heading', { name: 'Failed to load watchlist' }).count();
    throw new Error(
      `[E2E-03] watchlist cards not visible; failedState=${failedState}; api=${JSON.stringify(failures)}`,
      { cause: error },
    );
  }
  return cards;
}

/* ============================================================================
 * End-to-End Flow Tests — Complete User Journeys
 * ============================================================================
 *
 * Covers:
 *   - Full login -> dashboard -> analysis -> back flow
 *   - Clicking through all watchlist stocks to visit each analysis page
 *   - Navigating through all analysis tabs for each stock
 *   - Cross-page navigation consistency
 *   - Session persistence across page reloads
 *
 * Prerequisites:
 *   - Frontend running at localhost:3000
 *   - Backend running at localhost:8001
 *   - Auth state saved in e2e/.auth/user.json
 *   - Test user has watchlist with multiple stocks
 * ========================================================================== */

test.describe('E2E Flow — Login to Dashboard', () => {
  test('E2E-01: Full login flow navigates to dashboard', async ({ page }) => {
    const email = process.env.E2E_TEST_EMAIL;
    const password = process.env.E2E_TEST_PASSWORD;

    if (!email || !password) {
      throw new Error('E2E_TEST_EMAIL and E2E_TEST_PASSWORD are required for browser verification');
    }

    await page.goto('/login');

    await page.fill('#email', email);
    await page.fill('#password', password);

    const submitBtn = page.locator('button[type="submit"]');
    await submitBtn.click();

    // Wait for redirect to dashboard
    await page.waitForFunction(
      () => window.location.href.includes('/dashboard'),
      { timeout: 45000 }
    );

    expect(page.url()).toContain('/dashboard');

    // Dashboard should be fully loaded
    const header = page.locator('header[role="navigation"]');
    await expect(header).toBeVisible({ timeout: 15000 });
  });

  test('E2E-02: Session persists across page reload', async ({ page }) => {
    const email = process.env.E2E_TEST_EMAIL;
    const password = process.env.E2E_TEST_PASSWORD;

    if (!email || !password) {
      throw new Error('E2E_TEST_EMAIL and E2E_TEST_PASSWORD are required for browser verification');
    }

    // Login
    await page.goto('/login');
    await page.fill('#email', email);
    await page.fill('#password', password);
    await page.locator('button[type="submit"]').click();

    await page.waitForFunction(
      () => window.location.href.includes('/dashboard'),
      { timeout: 45000 }
    );

    // Reload the page
    await page.reload();
    await page.waitForTimeout(3000);

    // Should still be on dashboard (session persisted)
    expect(page.url()).toContain('/dashboard');
    const header = page.locator('header[role="navigation"]');
    await expect(header).toBeVisible({ timeout: 15000 });
  });
});

test.describe('E2E Flow — Dashboard Stock Navigation', () => {
  test('E2E-03: Click through each stock in watchlist to analysis page', async ({ page }) => {
    const failures = attachApiDiagnostics(page);
    const fixture = readFixture();
    await page.goto('/dashboard');

    // Wait until the manifest watchlist actually renders. A failed-watchlist
    // state now reports the failing API responses instead of an opaque timeout.
    await assertActiveWatchlist(page, fixture.watchlists.default);
    const stockCards = await waitForWatchlistCards(page, failures);
    const count = await stockCards.count();

    if (count === 0) {
      throw new Error(`[E2E-03] seeded watchlist has no rows; api=${JSON.stringify(failures)}`);
    }

    // Visit each stock's analysis page
    const visitedSymbols: string[] = [];

    for (let i = 0; i < Math.min(count, 10); i++) {
      // Navigate back to dashboard
      await page.goto('/dashboard');
      await assertActiveWatchlist(page, fixture.watchlists.default);
      const cards = await waitForWatchlistCards(page, failures);
      const currentCount = await cards.count();

      if (i >= currentCount) break;

      const card = cards.nth(i);
      const href = await card.getAttribute('href');
      const symbol = href?.split('/analysis/')?.[1];

      if (symbol && !visitedSymbols.includes(symbol)) {
        await card.click();
        await page.waitForURL(`**/analysis/${symbol}**`, { timeout: 15000 });

        // Verify analysis page loaded
        const heading = page.locator('h1', { hasText: symbol.toUpperCase() });
        await expect(heading).toBeVisible({ timeout: 10000 });

        visitedSymbols.push(symbol);
      }
    }

    // Should have visited at least one stock
    expect(visitedSymbols.length).toBeGreaterThan(0);
  });
});

test.describe('E2E Flow — Analysis Tab Walkthrough', () => {
  test('E2E-04: Visit AAPL analysis and click through all tabs', async ({ page }) => {
    await page.goto('/analysis/AAPL');
    await page.waitForTimeout(3000);

    // Verify page loaded
    const heading = page.locator('h1', { hasText: 'AAPL' });
    await expect(heading).toBeVisible({ timeout: 15000 });

    // List of tabs to visit
    const tabNames = [
      'Intrinsic',
      'Fundamentals',
      'Moat',
      'Dividend',
      'Market Comparison',
      'Technical',
      'Risk',
      'Super Investors',
      'Others',
    ];

    const visitedTabs: string[] = [];

    for (const tabName of tabNames) {
      const tab = page.locator('.glass-segmented button', { hasText: tabName });
      const exists = await tab.count();

      if (exists > 0) {
        await tab.click();
        await page.waitForTimeout(2000);

        // Verify tab is active
        const classAttr = await tab.getAttribute('class');
        expect(classAttr).toContain('active');

        // Verify URL is still correct
        expect(page.url()).toContain('/analysis/AAPL');

        visitedTabs.push(tabName);
      }
    }

    // Should have visited at least 5 tabs
    expect(visitedTabs.length).toBeGreaterThanOrEqual(5);
  });

  test('E2E-05: Intrinsic Value sub-methods walkthrough', async ({ page }) => {
    await page.goto('/analysis/AAPL');
    await page.waitForTimeout(3000);

    // Click Intrinsic tab first
    const intrinsicTab = page.locator('.glass-segmented button', { hasText: 'Intrinsic' });
    if (await intrinsicTab.count() > 0) {
      await intrinsicTab.click();
      await page.waitForTimeout(2000);
    }

    // Check for method selector
    const methodSelector = page.locator('[role="tablist"][aria-label="Valuation method"]');
    if (await methodSelector.isVisible({ timeout: 5000 }).catch(() => false)) {
      const methods = ['Overview', 'Rule #1', 'DCF', 'DDM', 'OE', 'RI'];
      const visitedMethods: string[] = [];

      for (const method of methods) {
        const methodTab = methodSelector.locator('button[role="tab"]', { hasText: method });
        if (await methodTab.count() > 0) {
          await methodTab.click();
          await page.waitForTimeout(1500);

          await expect(methodTab).toHaveAttribute('aria-selected', 'true');
          visitedMethods.push(method);
        }
      }

      // Should have visited multiple methods
      expect(visitedMethods.length).toBeGreaterThanOrEqual(3);
    }
  });
});

test.describe('E2E Flow — Multiple Stock Analysis Comparison', () => {
  test('E2E-06: Visit analysis for AAPL, MSFT, and GOOGL sequentially', async ({ page }) => {
    const symbols = ['AAPL', 'MSFT', 'GOOGL'];

    for (const symbol of symbols) {
      await page.goto(`/analysis/${symbol}`);
      await page.waitForTimeout(3000);

      // Verify page loaded with correct symbol
      const heading = page.locator('h1', { hasText: symbol });
      if (await heading.isVisible({ timeout: 10000 }).catch(() => false)) {
        await expect(heading).toBeVisible();

        // Verify tabs are present
        const tabBar = page.locator('.glass-segmented');
        await expect(tabBar).toBeVisible({ timeout: 5000 });

        // Click Fundamentals tab
        const fundTab = page.locator('.glass-segmented button', { hasText: 'Fundamentals' });
        if (await fundTab.count() > 0) {
          await fundTab.click();
          await page.waitForTimeout(1500);
          expect(page.url()).toContain(`/analysis/${symbol}`);
        }
      }
    }
  });
});

test.describe('E2E Flow — Cross-Page Navigation', () => {
  test('E2E-07: Navigate Dashboard -> Analysis -> Dashboard -> Analysis (different stock)', async ({ page }) => {
    await page.goto('/dashboard');
    await page.waitForTimeout(5000);

    const stockCards = page.locator('a[href*="/analysis/"]');
    const count = await stockCards.count();

    expect(count).toBeGreaterThanOrEqual(2);

    // Visit first stock
    const firstCard = stockCards.first();
    const firstHref = await firstCard.getAttribute('href');
    const firstSymbol = firstHref?.split('/analysis/')?.[1];

    await firstCard.click();
    await page.waitForURL(`**/analysis/${firstSymbol}**`, { timeout: 15000 });
    expect(page.url()).toContain(`/analysis/${firstSymbol}`);

    // Go back to dashboard
    const backBtn = page.locator('button[aria-label="Go back"]');
    if (await backBtn.isVisible({ timeout: 5000 })) {
      await backBtn.click();
      await page.waitForTimeout(2000);
      expect(page.url()).toContain('/dashboard');

      // Visit second stock
      const secondCards = page.locator('a[href*="/analysis/"]');
      if (await secondCards.count() > 1) {
        const secondCard = secondCards.nth(1);
        const secondHref = await secondCard.getAttribute('href');
        const secondSymbol = secondHref?.split('/analysis/')?.[1];

        await secondCard.click();
        await page.waitForURL(`**/analysis/${secondSymbol}**`, { timeout: 15000 });
        expect(page.url()).toContain(`/analysis/${secondSymbol}`);

        // Verify it's a different stock
        expect(secondSymbol).not.toBe(firstSymbol);
      }
    }
  });

  test('E2E-08: Navigate Analysis -> Portfolio -> Dashboard', async ({ page }) => {
    // Start at analysis
    await page.goto('/analysis/AAPL');
    await page.waitForTimeout(3000);

    // Navigate to portfolio via header (desktop + mobile nav both match)
    const portfolioLink = page.locator('a[href="/portfolio"]:visible').first();
    if (await portfolioLink.isVisible({ timeout: 5000 })) {
      await portfolioLink.click();
      await page.waitForURL('**/portfolio**', { timeout: 15000 });
      expect(page.url()).toContain('/portfolio');

      // Navigate to dashboard via header (logo + desktop + mobile all match)
      const dashboardLink = page.locator('a[href="/dashboard"]:visible').first();
      if (await dashboardLink.isVisible({ timeout: 5000 })) {
        await dashboardLink.click();
        await page.waitForURL('**/dashboard**', { timeout: 15000 });
        expect(page.url()).toContain('/dashboard');
      }
    }
  });
});

test.describe('E2E Flow — Full User Journey', () => {
  test('E2E-09: Complete journey: Login -> Dashboard -> Search -> Click Stock -> All Tabs -> AI Chat -> Back', async ({ page }) => {
    const email = process.env.E2E_TEST_EMAIL;
    const password = process.env.E2E_TEST_PASSWORD;

    if (!email || !password) {
      throw new Error('E2E_TEST_EMAIL and E2E_TEST_PASSWORD are required for browser verification');
    }

    // Step 1: Login
    await page.goto('/login');
    await page.fill('#email', email);
    await page.fill('#password', password);
    const submitBtn = page.locator('button[type="submit"]');
    await expect(submitBtn).toBeEnabled({ timeout: 10000 });
    await submitBtn.click();
    try {
      await page.waitForURL('**/dashboard**', { timeout: 45000 });
    } catch (firstError) {
      // A submit can be lost if it lands before the client form handler is
      // attached. Retry once, bounded; if the second attempt also fails the
      // test fails closed with the second timeout rather than being skipped.
      if (!page.url().includes('/login')) throw firstError;
      await submitBtn.click();
      await page.waitForURL('**/dashboard**', { timeout: 45000 });
    }
    expect(page.url()).toContain('/dashboard');

    // Step 2: Dashboard loaded
    const header = page.locator('header[role="navigation"]');
    await expect(header).toBeVisible({ timeout: 15000 });
    await page.waitForTimeout(3000);

    // Step 3: Search for a stock
    const searchInput = page.locator('input[placeholder*="Search stocks"]');
    if (await searchInput.isVisible({ timeout: 5000 }).catch(() => false)) {
      await searchInput.fill('AAP');
      await page.waitForTimeout(500);
    }

    // Step 4: Click a stock
    const stockCards = page.locator('a[href*="/analysis/"]');
    if (await stockCards.count() > 0) {
      const firstCard = stockCards.first();
      const href = await firstCard.getAttribute('href');
      const symbol = href?.split('/analysis/')?.[1];

      await firstCard.click();
      await page.waitForURL(`**/analysis/${symbol}**`, { timeout: 15000 });

      // Step 5: Walk through analysis tabs
      const tabNames = ['Intrinsic', 'Fundamentals', 'Dividend', 'Moat', 'Risk'];
      for (const tabName of tabNames) {
        const tab = page.locator('.glass-segmented button', { hasText: tabName });
        if (await tab.count() > 0) {
          await tab.click();
          await page.waitForTimeout(1000);
        }
      }

      // Step 6: Open AI Chat
      const chatToggle = page.locator('button[aria-label="Open AI assistant"]');
      if (await chatToggle.isVisible({ timeout: 5000 }).catch(() => false)) {
        await chatToggle.click();
        await page.waitForTimeout(1000);

        // Close chat
        const closeBtn = page.locator('button[aria-label="Close chat"]');
        if (await closeBtn.isVisible({ timeout: 3000 })) {
          await closeBtn.click();
        }
      }

      // Step 7: Navigate back
      const backBtn = page.locator('button[aria-label="Go back"]');
      if (await backBtn.isVisible({ timeout: 5000 })) {
        await backBtn.click();
        await page.waitForTimeout(2000);
        expect(page.url()).toContain('/dashboard');
      }
    }
  });
});

test.describe('E2E Flow — Performance & Stability', () => {
  test('E2E-10: Multiple page navigations do not cause memory leaks or errors', async ({ page }) => {
    const errors: string[] = [];
    page.on('pageerror', (err) => errors.push(err.message));

    // Navigate through multiple pages
    const pages = [
      '/dashboard',
      '/analysis/AAPL',
      '/dashboard',
      '/analysis/MSFT',
      '/dashboard',
      '/portfolio',
      '/dashboard',
    ];

    for (const url of pages) {
      await page.goto(url);
      await page.waitForTimeout(2000);
    }

    // No JavaScript errors should have occurred
    expect(errors).toHaveLength(0);
  });

  test('E2E-11: Analysis page loads within acceptable time', async ({ page }) => {
    const startTime = Date.now();

    await page.goto('/analysis/AAPL');

    // Wait for heading to appear
    const heading = page.locator('h1', { hasText: 'AAPL' });
    await expect(heading).toBeVisible({ timeout: 30000 });

    const loadTime = Date.now() - startTime;

    // Should load within 30 seconds
    expect(loadTime).toBeLessThan(30000);
  });

  test('E2E-12: Dashboard loads within acceptable time', async ({ page }) => {
    const startTime = Date.now();

    await page.goto('/dashboard');

    // Wait for header to appear
    const header = page.locator('header[role="navigation"]');
    await expect(header).toBeVisible({ timeout: 30000 });

    const loadTime = Date.now() - startTime;

    // Should load within 30 seconds
    expect(loadTime).toBeLessThan(30000);
  });
});
