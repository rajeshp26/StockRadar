import { expect, type Locator, type Page } from '@playwright/test';

// The production app is intentionally unchanged. These locators bind to the
// semantic DOM it already renders, so E2E never imports test-only app contracts.

/**
 * Wait for the portfolio page to fully load with overview data.
 * Ensures skeleton loaders have disappeared and real content is visible.
 */
export async function waitForPortfolioReady(page: Page): Promise<void> {
  // Wait for navigation to portfolio page
  await page.waitForURL('**/portfolio**', { timeout: 15000 });

  // Wait for skeleton loaders to disappear (data loaded)
  await page.waitForSelector('.glass-panel', { timeout: 15000 });

  // Small settle time for animations
  await page.waitForTimeout(500);

  // Overview data is loaded when the Total Value hero is visible. The lazy
  // performance body mounts only after scroll, so it is not a load barrier.
  await expect(getTotalValueCard(page)).toBeVisible({ timeout: 15000 });
}

/**
 * Switch the active tab in the portfolio page.
 */
export async function switchTab(page: Page, tabLabel: string): Promise<void> {
  const tab = page.locator('button', { hasText: tabLabel });
  await tab.waitFor({ state: 'visible', timeout: 5000 });
  // The tab strip is overflow-x-auto and re-renders under load can swallow a
  // single click (hit-test vs render race) — retry until the URL reflects the
  // tab instead of trusting one click. The URL param is the tab id, which is
  // not always the lowercased label ("Transaction" -> "transactions").
  const tabIds: Record<string, string> = {
    Overview: 'overview',
    Dividends: 'dividends',
    Transaction: 'transactions',
    Risk: 'risk',
  };
  const tabId = tabIds[tabLabel] ?? tabLabel.toLowerCase();
  await expect(async () => {
    await tab.click();
    await expect(page).toHaveURL(new RegExp(`tab=${tabId}`), { timeout: 3000 });
  }).toPass({ timeout: 15000 });
}

/**
 * Select an account from the AccountNavDropdown (Radix Select) by its
 * display text. Accounts render as "AccountName (TYPE)"; pass 'All Accounts'
 * to reset the filter.
 */
export async function selectAccount(page: Page, accountName: string): Promise<void> {
  const trigger = page.getByLabel('Select account');
  await trigger.waitFor({ state: 'visible', timeout: 5000 });
  await trigger.click();
  // Radix Select renders options in a portal; match by role with the display text.
  const option = page.getByRole('option', { name: accountName });
  await option.waitFor({ state: 'visible', timeout: 5000 });
  await option.click();
  await page.waitForTimeout(500);
}

export function getTotalValueCard(page: Page): Locator {
  return page
    .locator('div.glass-panel.rounded-lg.p-5')
    .filter({ has: page.getByText('Portfolio Value', { exact: true }) })
    .first();
}

/** Locate a KPI card through the semantic DOM the production app renders. */
export function getKpiCard(page: Page, label: string): Locator {
  return page
    .locator('div.glass-panel.rounded-lg.p-4')
    .filter({ has: page.getByText(label, { exact: true }) })
    .first();
}

export function getKpiGrid(page: Page): Locator {
  return page
    .locator('div.grid.gap-4')
    .filter({ has: page.getByText('Amount Invested', { exact: true }) })
    .first();
}

export function getKpiCardValue(card: Locator): Locator {
  return card.locator('p.text-xl').first();
}

export function getKpiCardSubValue(card: Locator): Locator {
  return card.locator('p.mt-1').first();
}

export function getTotalValue(page: Page): Locator {
  return getTotalValueCard(page).locator('p.text-3xl').first();
}

/**
 * Get the text content of a summary card by its label.
 */
export async function getSummaryCardValue(page: Page, label: string): Promise<string | null> {
  const value =
    label === 'Total Value' ? getTotalValue(page) : getKpiCardValue(getKpiCard(page, label));
  return (await value.textContent())?.trim() ?? null;
}

export function getPerformancePanel(page: Page): Locator {
  return page.locator('div.panel-solid', { hasText: 'Portfolio Performance' }).first();
}

export function getPerformanceHeading(page: Page): Locator {
  return getPerformancePanel(page).getByText('Portfolio Performance', { exact: true }).first();
}

export async function waitForPerformancePanel(page: Page): Promise<void> {
  await expect(getPerformancePanel(page)).toBeVisible({ timeout: 20000 });
  await expect(getPerformanceHeading(page)).toHaveText('Portfolio Performance');
}

/**
 * Bring the lazy wrapper into view with the element-level scroll API, then wait
 * for the mounted Recharts body. Absolute window.scrollTo does not move an
 * inner scroll container, which left IntersectionObserver untriggered earlier.
 */
export async function ensurePerformanceChartMounted(page: Page): Promise<void> {
  const heading = getPerformanceHeading(page);
  for (let i = 0; i < 12; i++) {
    if (await heading.count()) break;
    await page.evaluate(() => window.scrollBy(0, 400));
    await page.waitForTimeout(250);
  }
  await expect(heading).toBeVisible({ timeout: 20000 });
  await expect
    .poll(
      async () => (await page.locator('.recharts-surface').count()) > 0,
      { timeout: 20000, message: 'Lazy performance chart body should mount after scroll' },
    )
    .toBeTruthy();
}

/**
 * Check if a chart element is rendered on the page.
 * PortfolioPerformanceChart uses Recharts SVG elements.
 */
export async function isChartRendered(page: Page): Promise<boolean> {
  if (!(await getPerformanceHeading(page).isVisible().catch(() => false))) return false;
  return (await page.locator('.recharts-surface, .recharts-wrapper').count()) > 0;
}

/* ============================================================================
 * Dashboard Helpers
 * ========================================================================== */

/**
 * Wait for the dashboard page to fully load with watchlist data.
 */
export async function waitForDashboardReady(page: Page): Promise<void> {
  await page.waitForURL('**/dashboard**', { timeout: 15000 });
  const header = page.locator('header[role="navigation"]');
  await header.waitFor({ state: 'visible', timeout: 15000 });
  await page.waitForTimeout(3000);
}

/**
 * Get all visible stock cards (links to /analysis) on the dashboard.
 */
export async function getStockCards(page: Page) {
  return page.locator('a[href*="/analysis/"]');
}

/**
 * Get the count of visible stock cards on the dashboard.
 */
export async function getStockCount(page: Page): Promise<number> {
  const cards = getStockCards(page);
  return (await cards).count();
}

/* ============================================================================
 * Analysis Page Helpers
 * ========================================================================== */

/**
 * Wait for analysis page to fully load with tabs visible.
 */
export async function waitForAnalysisReady(page: Page, symbol: string): Promise<void> {
  await page.waitForURL(`**/analysis/${symbol}**`, { timeout: 15000 });
  const heading = page.locator('h1', { hasText: symbol });
  await heading.waitFor({ state: 'visible', timeout: 15000 });
  const tabBar = page.locator('.glass-segmented');
  await tabBar.waitFor({ state: 'visible', timeout: 15000 });
  await page.waitForTimeout(2000);
}

/**
 * Click a specific analysis tab by name.
 */
export async function clickAnalysisTab(page: Page, tabName: string): Promise<void> {
  const tab = page.locator('.glass-segmented button', { hasText: tabName });
  await tab.waitFor({ state: 'visible', timeout: 10000 });
  await tab.click();
  await page.waitForTimeout(1000);
}

/**
 * Get all visible analysis tab names.
 */
export async function getAnalysisTabNames(page: Page): Promise<string[]> {
  const tabBar = page.locator('.glass-segmented');
  const tabs = tabBar.locator('button');
  const count = await tabs.count();
  const names: string[] = [];
  for (let i = 0; i < count; i++) {
    const text = await tabs.nth(i).textContent();
    if (text) names.push(text.trim());
  }
  return names;
}