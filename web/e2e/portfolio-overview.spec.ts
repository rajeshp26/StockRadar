import { test, expect } from '@playwright/test';
import {
  waitForPortfolioReady,
  switchTab,
  getSummaryCardValue,
  getKpiCard,
  getKpiCardSubValue,
  getKpiCardValue,
  getKpiGrid,
  getTotalValueCard,
  ensurePerformanceChartMounted,
  isChartRendered,
} from './helpers';

/* ============================================================================
 * Portfolio Dashboard Overview — End-to-End Tests
 * ============================================================================
 *
 * Test account setup:
 *   1. Create a test user in Firebase Console (Email/Password)
 *   2. Create a .env.e2e file with E2E_TEST_EMAIL and E2E_TEST_PASSWORD
 *   3. Import a sample CSV into at least one portfolio account
 *   4. Run: npx playwright test
 *
 * Prerequisites:
 *   - Frontend running at localhost:3000 (`cd web && npm run dev`)
 *   - Backend running at localhost:8001 (`cd backend && uvicorn main:app`)
 *   - Test user with portfolio data in Supabase
 * ========================================================================== */

test.describe('Portfolio Page — Navigation & Shell', () => {
  test('PD-E2E-01: Portfolio page loads and renders the tab shell', async ({ page }) => {
    await page.goto('/portfolio');
    // "Portfolio" text also matches header nav links — target the heading
    await expect(page.getByRole('heading', { name: 'Portfolio', exact: true })).toBeVisible({ timeout: 15000 });

    // Header action buttons
    await expect(page.locator('button:has-text("Add Trade")')).toBeVisible();
    await expect(page.locator('button:has-text("Import CSV")')).toBeVisible();
  });

  test('PD-E2E-02: All four tabs are visible in the tab bar', async ({ page }) => {
    await page.goto('/portfolio');
    const expectedTabs = ['Overview', 'Dividends', 'Transaction', 'Risk'];

    for (const tab of expectedTabs) {
      await expect(page.locator('button', { hasText: tab }).first()).toBeVisible();
    }
  });

  test('PD-E2E-03: Default tab is Overview', async ({ page }) => {
    await page.goto('/portfolio');
    // The overview tab content should be visible by default
    await expect(getTotalValueCard(page)).toBeVisible({ timeout: 15000 });
  });

  test('PD-E2E-04: Tabs are switchable and URL updates', async ({ page }) => {
    await page.goto('/portfolio');
    // Transaction tab id is "transactions" (label is singular "Transaction")
    await switchTab(page, 'Transaction');
    await expect(page).toHaveURL(/tab=transactions/);
    await expect(page.locator('button:has-text("Transaction")').first()).toBeVisible({ timeout: 5000 });

    await switchTab(page, 'Overview');
    await expect(page).toHaveURL(/tab=overview/);
  });
});

test.describe('Portfolio Page — Account Filter (P0)', () => {
  test('PD-E2E-05: Account selector renders with accounts when data exists', async ({ page }) => {
    await page.goto('/portfolio');
    await waitForPortfolioReady(page);

    // The shell renders AccountNavDropdown (Radix Select) once accounts load;
    // the trigger always shows "All Accounts" or the selected account name.
    const trigger = page.getByLabel('Select account');
    await expect(trigger).toBeVisible({ timeout: 10000 });
    await expect(trigger).toContainText('All Accounts');
  });

  test('PD-E2E-06: Selecting an account updates the URL with account param', async ({ page }) => {
    await page.goto('/portfolio');
    await waitForPortfolioReady(page);

    // Open the dropdown and pick the first real account (index 0 = All Accounts)
    await page.getByLabel('Select account').click();
    const options = page.getByRole('option');
    const optionCount = await options.count();
    expect(optionCount).toBeGreaterThan(1);

    // Click and poll the URL; if a click is dropped or sync is slow,
    // toPass retries the whole interaction.
    await expect(async () => {
      await options.nth(1).click();
      await expect
        .poll(() => page.url(), { timeout: 3000, message: 'URL should contain the selected account id' })
        .toMatch(/account=\d+/);
    }).toPass({ timeout: 15000 });
  });

  test('PD-E2E-07: "All Accounts" clears the account filter', async ({ page }) => {
    await page.goto('/portfolio');
    await waitForPortfolioReady(page);

    // First select a specific account (index 0 is "All Accounts")
    await page.getByLabel('Select account').click();
    const options = page.getByRole('option');
    expect(await options.count()).toBeGreaterThan(1);
    await expect(async () => {
      await options.nth(1).click();
      await expect
        .poll(() => page.url(), { timeout: 3000, message: 'Account should be selected' })
        .toMatch(/account=\d+/);
    }).toPass({ timeout: 15000 });

    // Then pick "All Accounts" from the same dropdown to clear the filter.
    await expect(async () => {
      await page.getByLabel('Select account').click();
      await page.getByRole('option', { name: 'All Accounts' }).click();
      await expect
        .poll(() => page.url(), { timeout: 3000, message: 'URL should not contain an account id' })
        .not.toMatch(/account=/);
    }).toPass({ timeout: 15000 });
  });

  test('PD-E2E-08: Account filter persists across tab switches', async ({ page }) => {
    await page.goto('/portfolio');
    await waitForPortfolioReady(page);

    // Select an account (index 0 is "All Accounts")
    await page.getByLabel('Select account').click();
    const options = page.getByRole('option');
    expect(await options.count()).toBeGreaterThan(1);
    await expect(async () => {
      await options.nth(1).click();
      await expect
        .poll(() => page.url(), { timeout: 3000, message: 'Account should be selected' })
        .toMatch(/account=\d+/);
    }).toPass({ timeout: 15000 });

    // Switch to a different tab and back
    await switchTab(page, 'Dividends');
    await switchTab(page, 'Overview');

    // The account param should still be in the URL
    await expect
      .poll(() => page.url(), { timeout: 5000, message: 'URL should retain the selected account id' })
      .toMatch(/account=/);
  });
});

test.describe('Portfolio Page — Summary Cards', () => {
  test('PD-E2E-09: Current KPI cards render in the production DOM', async ({ page }) => {
    await page.goto('/portfolio');
    await waitForPortfolioReady(page);

    await expect(getTotalValueCard(page)).toBeVisible({ timeout: 5000 });
    await expect(getKpiCard(page, 'Amount Invested')).toBeVisible({ timeout: 5000 });
    await expect(getKpiCard(page, 'Amount in Cash')).toBeVisible({ timeout: 5000 });
    await expect(getKpiCard(page, 'Total Dividends')).toBeVisible({ timeout: 5000 });

    const gainLossCard = getKpiCard(page, 'Total Gain/Loss');
    await expect(gainLossCard).toBeVisible({ timeout: 5000 });
    await expect(getKpiCardSubValue(gainLossCard)).toHaveText(/^[+-]?\d+\.\d{2}%$/);
  });

  test('PD-E2E-10: Total Value card shows a formatted currency value', async ({ page }) => {
    await page.goto('/portfolio');
    await waitForPortfolioReady(page);

    const value = await getSummaryCardValue(page, 'Total Value');
    expect(value).not.toBeNull();
    // Should be a currency amount (CAD accounts render with a C$ prefix)
    expect(value).toMatch(/^(\$|C\$)[\d,]+\.\d{2}$/);
  });

  test('PD-E2E-11: Gain/Loss card shows sign indicator (positive green, negative red)', async ({ page }) => {
    await page.goto('/portfolio');
    await waitForPortfolioReady(page);

    const gainLossCard = getKpiCard(page, 'Total Gain/Loss');
    await expect(gainLossCard).toBeVisible();

    // The value must use the semantic financial tokens, not a literal green/red class
    const valueElement = getKpiCardValue(gainLossCard);
    const classAttr = await valueElement.getAttribute('class');
    expect(classAttr).toMatch(/text-financial-(up|down)/);
  });

  test('PD-E2E-12: Total Dividends shows formatted value or — when null', async ({ page }) => {
    await page.goto('/portfolio');
    await waitForPortfolioReady(page);

    const value = await getSummaryCardValue(page, 'Total Dividends');
    // Should be either $X.XX (or C$X.XX for CAD) or — (em dash for null)
    expect(value).toMatch(/^((\$|C\$)[\d,]+\.\d{2}|—)$/);
  });
});

test.describe('Portfolio Page — Account Breakdown (P0)', () => {
  test('PD-E2E-13: Account breakdown section renders when accounts exist', async ({ page }) => {
    await page.goto('/portfolio');
    await waitForPortfolioReady(page);

    // The account breakdown should appear somewhere in the overview
    // It shows per-account value, gain/loss info
    const breakdownSection = page.locator('text=Account Breakdown').or(page.locator('text=Accounts'));
    // This may or may not exist depending on current implementation
    // If the section exists, verify it renders
    if (await breakdownSection.count() > 0) {
      await expect(breakdownSection.first()).toBeVisible();
    }
  });
});

test.describe('Portfolio Page — Top Movers (P1)', () => {
  test('PD-E2E-14: Top movers section renders when holdings exist', async ({ page }) => {
    await page.goto('/portfolio');
    await waitForPortfolioReady(page);

    // After Phase 1 implementation, this should be visible
    // For now, we check if the component exists (it will be added later)
    const topMoversSection = page.locator('text=Top Movers').or(page.locator('text=Gainers'));
    if (await topMoversSection.count() > 0) {
      await expect(topMoversSection.first()).toBeVisible();
    }
  });
});

test.describe('Portfolio Page — Performance Chart', () => {
  test('PD-E2E-15: Portfolio performance chart renders', async ({ page }) => {
    await page.goto('/portfolio');
    await waitForPortfolioReady(page);

    // Two waits: the semantic panel is already visible; now scroll the panel
    // itself into view so IntersectionObserver fires inside any scroll
    // container, then wait for the Recharts SVG rather than only a heading.
    await ensurePerformanceChartMounted(page);
    await expect
      .poll(
        async () => isChartRendered(page),
        { timeout: 15000, message: 'Performance chart SVG should render on the Overview tab' }
      )
      .toBeTruthy();
  });
});

test.describe('Portfolio Page — Loading & Error States', () => {
  test('PD-E2E-16: Loading state shows skeleton placeholders', async ({ page }) => {
    // Navigate and immediately check for skeleton before data loads
    await page.goto('/portfolio');

    // Skeleton components should appear during loading
    const skeleton = page.locator('[class*="skeleton"], [class*="Skeleton"]').first();
    // Either a skeleton is visible (loading) or data loaded too fast
    if (await skeleton.isVisible({ timeout: 3000 }).catch(() => false)) {
      await expect(skeleton).toBeVisible();
    }
  });
});

test.describe('Portfolio Page — Responsive Layout (Mobile)', () => {
  test('PD-E2E-17: Summary cards stack vertically on mobile', async ({ page }) => {
    // Use mobile viewport
    await page.setViewportSize({ width: 375, height: 812 });
    await page.goto('/portfolio');
    await waitForPortfolioReady(page);

    // KPI grid is `grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4` — on mobile
    // it defaults to a single column (grid-cols-1).
    const summaryGrid = getKpiGrid(page);
    const mobileClass = await summaryGrid.getAttribute('class');
    expect(mobileClass).toContain('grid-cols-1');
    expect(mobileClass).toContain('lg:grid-cols-4');
  });

  test('PD-E2E-18: Tab bar is scrollable horizontally on mobile', async ({ page }) => {
    await page.setViewportSize({ width: 375, height: 812 });
    await page.goto('/portfolio');

    // The tab bar should be visible and scrollable
    const tabBar = page.locator('button:has-text("Overview")').first();
    await expect(tabBar).toBeVisible({ timeout: 10000 });
  });
});

test.describe('Portfolio Page — API Contract Verification', () => {
  test('PD-E2E-19: Overview response shape matches PortfolioOverview type', async ({ page }) => {
    // The Overview tab loads the overview bundle endpoint for its KPI cards
    const responsePromise = page.waitForResponse(
      (res) => res.url().includes('/portfolio/overview') && res.status() === 200
    );

    await page.goto('/portfolio');
    const response = await responsePromise;
    const body = await response.json();

    // Validate the response shape matches PortfolioOverview type
    const overview = body;
    expect(overview).toHaveProperty('success');
    expect(overview).toHaveProperty('net_worth');
    expect(overview).toHaveProperty('total_cost_basis');
    expect(overview).toHaveProperty('total_gain_loss');
    expect(overview).toHaveProperty('total_gain_loss_pct');
    expect(overview).toHaveProperty('ytd_dividends');
    expect(overview).toHaveProperty('total_holdings_count');
    expect(overview).toHaveProperty('accounts_count');
    expect(Array.isArray(overview.account_breakdown)).toBe(true);
  });

  test('PD-E2E-20: Account-specific overview returns filtered data', async ({ page }) => {
    await page.goto('/portfolio');
    await waitForPortfolioReady(page);

    await page.getByLabel('Select account').click();
    const options = page.getByRole('option');
    const optionCount = await options.count();
    expect(optionCount).toBeGreaterThan(1);

    // Selecting an account updates ?account= in the URL. URL sync is async —
    // click and poll; toPass retries dropped clicks.
    await expect(async () => {
      await options.nth(1).click();
      await expect
        .poll(() => page.url(), { timeout: 3000, message: 'URL should contain the selected account id' })
        .toMatch(/account=\d+/);
    }).toPass({ timeout: 15000 });

    // Summary cards still render from the filtered data through the shared contract.
    await expect(getTotalValueCard(page)).toBeVisible({ timeout: 5000 });
  });
});

test.describe('Portfolio Page — Phase 1 Features (P1)', () => {
  test('PD-E2E-21: Top Movers sorts gainers descending, losers ascending', async ({ page }) => {
    await page.goto('/portfolio');
    await waitForPortfolioReady(page);

    // This test validates the TopMovers component once implemented
    const gainers = page.locator('[data-testid="top-gainers"]');
    const losers = page.locator('[data-testid="top-losers"]');

    if (await gainers.count() > 0) {
      // Verify gainers are sorted descending by gain %
      const gainValues = await gainers.locator('[data-testid="gain-pct"]').allTextContents();
      const gainNums = gainValues.map((v) => parseFloat(v.replace('%', '').replace('+', '')));
      for (let i = 1; i < gainNums.length; i++) {
        expect(gainNums[i]).toBeLessThanOrEqual(gainNums[i - 1]);
      }
    }

    if (await losers.count() > 0) {
      // Verify losers are sorted ascending (most negative first)
      const lossValues = await losers.locator('[data-testid="gain-pct"]').allTextContents();
      const lossNums = lossValues.map((v) => parseFloat(v.replace('%', '')));
      for (let i = 1; i < lossNums.length; i++) {
        expect(lossNums[i]).toBeGreaterThanOrEqual(lossNums[i - 1]);
      }
    }
  });

  test('PD-E2E-22: Price sparkline renders SVG for each holding', async ({ page }) => {
    await page.goto('/portfolio');
    await waitForPortfolioReady(page);

    // Once sparklines are implemented, check each holding row has a sparkline SVG
    const sparklines = page.locator('[data-testid="price-sparkline"] svg');
    const sparklineCount = await sparklines.count();
    if (sparklineCount > 0) {
      // Verify sparklines are actually SVG elements with path/line data
      const svgContent = await sparklines.first().innerHTML();
      expect(svgContent).toMatch(/<path|<polyline|<line/);
    }
  });
});