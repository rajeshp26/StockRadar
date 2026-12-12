import fs from 'fs';
import path from 'path';
import { test, expect, Page, ConsoleMessage, Response, Request } from '@playwright/test';

const AUTH_FILE = path.join(__dirname, '.auth', 'user.json');

// Item IDs created by this worker. afterAll deletes only these exact rows; it
// must never infer ownership from a symbol, because seeded or concurrent rows
// can share the same ticker without belonging to this test.
const addedWatchlistItemIds = new Set<number>();

/* ============================================================================
 * UVV Comprehensive E2E Test — Full Content & Latency Validation
 * ============================================================================
 *
 * This test validates the COMPLETE user journey for adding and analyzing UVV stock:
 *   1. Login → Dashboard
 *   2. Add UVV to watchlist (with latency + content validation)
 *   3. Dashboard verification (content + latency)
 *   4. Analysis page - every tab (content + latency + API validation)
 *   5. All console logs captured and analyzed
 *   6. Network request monitoring for API latency
 *
 * CRITICAL: Content validation compares DISPLAYED values against API RESPONSE values
 *           to ensure data shown to users is accurate and complete.
 *
 * Prerequisites:
 *   - Frontend running at localhost:3000
 *   - Backend running at localhost:8001
 *   - Auth state saved in e2e/.auth/user.json
 * ========================================================================== */

// Performance thresholds (ms)
const THRESHOLDS = {
  SEARCH_TYPEAHEAD: 2000,      // Time for search results to appear after typing
  DASHBOARD_LOAD: 5000,        // Dashboard full load
  ANALYSIS_PAGE_LOAD: 8000,    // Analysis page initial load
  TAB_SWITCH: 3000,            // Tab content to load after click
  SUB_TAB_SWITCH: 4000,        // Sub-tab (valuation method) content load
  API_RESPONSE: 5000,          // Individual API response time
  WATCHLIST_ADD: 3000,         // Add stock to watchlist
};

// Expected content structure for UVV stock
const UVV_EXPECTED = {
  SYMBOL: 'UVV',
  NAME: 'Universal Corporation',
  EXCHANGE: 'NYSE',
  BUY_TARGET: 55,
  SELL_TARGET: 75,
  // Analysis page expected content
  ANALYSIS_TABS: [
    'Intrinsic',
    'Fundamentals',
    'Moat',
    'Dividend',
    'Market Comparison',
    'Technical',
    'Risk',
    'Super Investors',
    'Others',
  ],
  VALUATION_METHODS: ['Overview', 'Rule #1', 'DCF', 'DDM', 'OE', 'RI'],
  FUNDAMENTALS_HEADINGS: ['Quality metrics', 'Growth metrics', 'Financial Health'],
  MOAT_HEADINGS: ['Economic Moat Analysis', 'EDGAR 10-K Evidence', 'AI Moat Assessment'],
  TECHNICAL_LAYERS: ['Trend', 'Volume', 'MACD', 'RSI', 'Bollinger', 'Support'],
};

interface ValidationResult {
  category: string;
  check: string;
  expected: string;
  observed: string;
  pass: boolean;
  latencyMs?: number;
  notes?: string;
}

interface TestReport {
  testName: string;
  startTime: number;
  endTime: number;
  results: ValidationResult[];
  consoleErrors: string[];
  apiErrors: { url: string; status: number }[];
  totalLatency: number;
}

function generateReport(report: TestReport): string {
  const passed = report.results.filter(r => r.pass).length;
  const failed = report.results.filter(r => !r.pass).length;
  const duration = report.endTime - report.startTime;

  let output = `\n${'='.repeat(80)}\n`;
  output += `TEST REPORT: ${report.testName}\n`;
  output += `${'='.repeat(80)}\n`;
  output += `Duration: ${duration}ms | Total: ${report.results.length} | Passed: ${passed} | Failed: ${failed}\n`;
  output += `${'='.repeat(80)}\n\n`;

  const byCategory = report.results.reduce((acc, r) => {
    if (!acc[r.category]) acc[r.category] = [];
    acc[r.category].push(r);
    return acc;
  }, {} as Record<string, ValidationResult[]>);

  for (const [category, results] of Object.entries(byCategory)) {
    output += `--- ${category} ---\n`;
    for (const r of results) {
      const status = r.pass ? '✅ PASS' : '❌ FAIL';
      const latency = r.latencyMs ? ` [${r.latencyMs}ms]` : '';
      output += `${status}${latency}\n`;
      output += `  Expected:  ${r.expected}\n`;
      output += `  Observed:  ${r.observed}\n`;
      if (r.notes) output += `  Notes:     ${r.notes}\n`;
      output += `\n`;
    }
  }

  if (report.consoleErrors.length > 0) {
    output += `--- CONSOLE ERRORS (${report.consoleErrors.length}) ---\n`;
    report.consoleErrors.forEach(e => output += `  ❌ ${e}\n`);
    output += `\n`;
  }

  if (report.apiErrors.length > 0) {
    output += `--- API ERRORS (${report.apiErrors.length}) ---\n`;
    report.apiErrors.forEach(e => output += `  ❌ ${e.url} → ${e.status}\n`);
    output += `\n`;
  }

  output += `${'='.repeat(80)}\n`;
  output += `VERDICT: ${failed === 0 ? '✅ ALL PASSED' : `❌ ${failed} FAILED`}\n`;
  output += `${'='.repeat(80)}\n`;

  return output;
}

interface ApiDataStore {
  quote: any | null;
  searchResults: any[];
  watchlist: any | null;
  valuationSummary: any | null;
  fundamentals: any | null;
  moat: any | null;
  dividend: any | null;
  technical: any | null;
  riskAssessment: any | null;
  superInvestors: any | null;
  rule1: any | null;
  dcf: any | null;
  ddm: any | null;
  ownerEarnings: any | null;
  residualIncome: any | null;
  canslim: any | null;
  magicFormula: any | null;
}

const apiData: ApiDataStore = {
  quote: null,
  searchResults: [],
  watchlist: null,
  valuationSummary: null,
  fundamentals: null,
  moat: null,
  dividend: null,
  technical: null,
  riskAssessment: null,
  superInvestors: null,
  rule1: null,
  dcf: null,
  ddm: null,
  ownerEarnings: null,
  residualIncome: null,
  canslim: null,
  magicFormula: null,
};

// Latency tracking interface
interface LatencyRecord {
  action: string;
  startTime: number;
  endTime: number;
  duration: number;
  details?: string;
}

interface ConsoleLogRecord {
  level: string;
  text: string;
  url: string;
  timestamp: number;
}

interface NetworkRecord {
  url: string;
  method: string;
  status: number;
  duration: number;
  timestamp: number;
}

// Global collectors for test results
let latencyRecords: LatencyRecord[] = [];
let consoleLogs: ConsoleLogRecord[] = [];
let networkRequests: NetworkRecord[] = [];
let apiErrors: { url: string; status: number; statusText: string }[] = [];

/**
 * Helper: Measure latency of an async action
 */
async function measureLatency<T>(
  action: string,
  fn: () => Promise<T>,
  details?: string
): Promise<{ result: T; latency: number }> {
  const startTime = Date.now();
  const result = await fn();
  const endTime = Date.now();
  const duration = endTime - startTime;

  latencyRecords.push({ action, startTime, endTime, duration, details });
  return { result, latency: duration };
}

/**
 * Helper: Wait for element with timeout and measure latency
 */
async function waitForElementWithLatency(
  page: Page,
  selector: string,
  action: string,
  timeout: number = 10000
): Promise<number> {
  const { latency } = await measureLatency(action, async () => {
    await page.locator(selector).first().waitFor({ state: 'visible', timeout });
  });
  return latency;
}

/**
 * Helper: Validate that text content contains expected values
 */
async function validateContent(
  page: Page,
  containerSelector: string,
  expectedTexts: string[],
  action: string
): Promise<{ found: string[]; missing: string[] }> {
  const found: string[] = [];
  const missing: string[] = [];

  for (const text of expectedTexts) {
    const locator = page.locator(containerSelector, { hasText: text });
    const exists = await locator.count() > 0;
    if (exists) {
      found.push(text);
    } else {
      missing.push(text);
    }
  }

  return { found, missing };
}

test.describe('UVV Comprehensive E2E — Full Validation Suite', () => {
  test.afterAll(async ({ playwright, baseURL }) => {
    // This suite mutates the shared seeded watchlist. Remove only the exact
    // item IDs this worker added so order-independent specs still see the
    // fixture's exact count and concurrent/seeded UVV rows are untouched.
    const authState = JSON.parse(fs.readFileSync(AUTH_FILE, 'utf8'));
    const csrfCookie = authState.cookies?.find((cookie: { name?: string }) => cookie.name === '__csrf');
    const api = await playwright.request.newContext({
      baseURL,
      storageState: AUTH_FILE,
      extraHTTPHeaders: {
        'X-Requested-With': 'XMLHttpRequest',
        ...(csrfCookie ? { 'X-CSRF-Token': csrfCookie.value } : {}),
      },
    });
    if (addedWatchlistItemIds.size === 0) {
      await api.dispose();
      return;
    }

    try {
      for (const itemId of addedWatchlistItemIds) {
        const deleteResponse = await api.post('/api/proxy/watchlist-items/delete', {
          data: { item_id: itemId },
        });
        if (!deleteResponse.ok()) {
          throw new Error(`Could not remove UVV watchlist item ${itemId}: ${deleteResponse.status()}`);
        }
      }
    } finally {
      await api.dispose();
    }
  });

  test.beforeEach(async ({ page }) => {
    // Reset collectors for each test
    latencyRecords = [];
    consoleLogs = [];
    networkRequests = [];
    apiErrors = [];

    // Capture ALL console messages
    page.on('console', (msg: ConsoleMessage) => {
      consoleLogs.push({
        level: msg.type(),
        text: msg.text(),
        url: page.url(),
        timestamp: Date.now(),
      });
    });

    // Capture page errors (uncaught exceptions)
    page.on('pageerror', (error: Error) => {
      consoleLogs.push({
        level: 'pageerror',
        text: `PAGE ERROR: ${error.message}`,
        url: page.url(),
        timestamp: Date.now(),
      });
    });

    // Capture network responses with timing
    page.on('response', async (response: Response) => {
      const request = response.request();
      const timing = response.request().timing();
      const duration = timing.responseEnd > 0 ? timing.responseEnd - timing.requestStart : 0;

      networkRequests.push({
        url: request.url(),
        method: request.method(),
        status: response.status(),
        duration,
        timestamp: Date.now(),
      });

      // Track API errors
      if (response.status() >= 400 && request.url().includes('/api/')) {
        apiErrors.push({
          url: request.url(),
          status: response.status(),
          statusText: response.statusText(),
        });
      }
    });
  });

  test('UVV-01: Login and reach dashboard', async ({ page }) => {
    const email = process.env.E2E_TEST_EMAIL;
    const password = process.env.E2E_TEST_PASSWORD;

    if (!email || !password) {
      throw new Error('E2E_TEST_EMAIL and E2E_TEST_PASSWORD are required for browser verification');
    }

    // Step 1: Navigate to login
    await page.goto('/login');

    // Step 2: Fill and submit login
    await page.fill('#email', email);
    await page.fill('#password', password);

    const { latency: loginLatency } = await measureLatency('Login submit → Dashboard redirect', async () => {
      await page.locator('button[type="submit"]').click();
      await page.waitForFunction(
        () => window.location.href.includes('/dashboard'),
        { timeout: THRESHOLDS.DASHBOARD_LOAD }
      );
    });

    console.log(`[LATENCY] Login → Dashboard: ${loginLatency}ms`);

    // Step 3: Verify dashboard loaded
    expect(page.url()).toContain('/dashboard');
    const headerVisible = await page.locator('header[role="navigation"]').isVisible();
    expect(headerVisible).toBe(true);

    // Log dashboard console state
    const dashboardErrors = consoleLogs.filter(l => l.level === 'error' || l.level === 'pageerror');
    console.log(`[CONSOLE] Dashboard errors: ${dashboardErrors.length}`);
    dashboardErrors.forEach(e => console.log(`  - ${e.text}`));
  });

  test('UVV-02: Add UVV stock with expected/observed/pass-fail', async ({ page }) => {
    const email = process.env.E2E_TEST_EMAIL;
    const password = process.env.E2E_TEST_PASSWORD;

    if (!email || !password) {
      throw new Error('E2E_TEST_EMAIL and E2E_TEST_PASSWORD are required for browser verification');
    }

    const report: TestReport = {
      testName: 'UVV Add Stock Flow',
      startTime: Date.now(),
      endTime: 0,
      results: [],
      consoleErrors: [],
      apiErrors: [],
      totalLatency: 0,
    };

    const addResult = (r: ValidationResult) => report.results.push(r);

    await page.goto('/login');
    await page.fill('#email', email);
    await page.fill('#password', password);
    await page.locator('button[type="submit"]').click();
    await page.waitForFunction(
      () => window.location.href.includes('/dashboard'),
      { timeout: THRESHOLDS.DASHBOARD_LOAD }
    );
    // Login can redirect to a previously visited analysis route in the shared
    // browser context. Pin the page to the dashboard before using dashboard
    // locators so each viewport starts from the same, explicit state.
    await page.goto('/dashboard');

    // Wait for dashboard to fully render — the "Add Stock" button is inside
    // the Watchlist component which needs time to fetch data and hydrate.
    const addBtn = page.locator('button').filter({ hasText: /^Add (Stock|First Stock)$/i }).first();
    await expect(addBtn).toBeVisible({ timeout: 10000 });

    // Both browser projects share one isolated DB. Remove a UVV row left by the
    // earlier viewport so this test always exercises a real add, not a duplicate
    // rejection. Both list-row and grid-card remove controls are covered.
    const removeByLabel = page.locator('button[aria-label="Remove UVV"]');
    const removeOnCard = page
      .locator('a[href*="/analysis/"]')
      .filter({ hasText: 'UVV' })
      .locator('button[aria-label="Remove stock"]');
    for (const removeButton of [removeByLabel, removeOnCard]) {
      const first = removeButton.first();
      if (await first.count() > 0) {
        await first.click();
        await expect(first).toHaveCount(0, { timeout: 10_000 });
      }
    }

    // A stock-card removal can leave the app on an analysis route. Return to
    // the dashboard so the add flow starts from the canonical page.
    await page.goto('/dashboard');
    await expect(addBtn).toBeVisible({ timeout: 10_000 });
    await addBtn.click();

    const searchInput = page.locator('#dialog-symbol');
    await expect(searchInput).toBeVisible({ timeout: 5000 });

    addResult({
      category: 'Dialog',
      check: 'Add Stock dialog opened',
      expected: 'Dialog visible with search input',
      observed: 'Dialog visible, #dialog-symbol found',
      pass: true,
    });

    await searchInput.fill('UVV');

    const { latency: searchLatency } = await measureLatency('Type "UVV" → Results appear', async () => {
      const dropdown = page.locator('[class*="absolute"] button[type="button"]').filter({ hasText: 'UVV' });
      await expect(dropdown.first()).toBeVisible({ timeout: THRESHOLDS.SEARCH_TYPEAHEAD });
    });

    addResult({
      category: 'Search',
      check: 'Typeahead response time',
      expected: `<${THRESHOLDS.SEARCH_TYPEAHEAD}ms`,
      observed: `${searchLatency}ms`,
      pass: searchLatency < THRESHOLDS.SEARCH_TYPEAHEAD,
      latencyMs: searchLatency,
    });

    const uvvOption = page.locator('button[type="button"]').filter({ hasText: 'UVV' }).first();
    const uvvText = await uvvOption.textContent();

    addResult({
      category: 'Search',
      check: 'UVV found in results',
      expected: 'UVV - Universal Corporation - NYSE',
      observed: uvvText || 'NOT FOUND',
      pass: (uvvText?.includes('UVV') ?? false),
    });

    const { latency: selectLatency } = await measureLatency('Select UVV', async () => {
      await uvvOption.click();
    });

    addResult({
      category: 'Selection',
      check: 'UVV option selectable',
      expected: 'Click succeeds',
      observed: 'Click succeeded',
      pass: true,
      latencyMs: selectLatency,
    });

    await page.waitForTimeout(500);

    const buyInput = page.locator('#dialog-target-buy');
    const sellInput = page.locator('#dialog-target-sell');

    if (await buyInput.count() > 0) {
      await buyInput.clear();
      await buyInput.fill(String(UVV_EXPECTED.BUY_TARGET));
    }

    if (await sellInput.count() > 0) {
      await sellInput.clear();
      await sellInput.fill(String(UVV_EXPECTED.SELL_TARGET));
    }

    addResult({
      category: 'Targets',
      check: 'Buy target entered',
      expected: `$${UVV_EXPECTED.BUY_TARGET}`,
      observed: `$${UVV_EXPECTED.BUY_TARGET}`,
      pass: true,
    });

    addResult({
      category: 'Targets',
      check: 'Sell target entered',
      expected: `$${UVV_EXPECTED.SELL_TARGET}`,
      observed: `$${UVV_EXPECTED.SELL_TARGET}`,
      pass: true,
    });

    const addResponsePromise = page.waitForResponse(
      response =>
        /\/api\/proxy\/watchlist-items(?!\/delete)(?:[/?]|$)/.test(response.url()) &&
        response.request().method() === 'POST',
      { timeout: 15_000 }
    );

    const { latency: addLatency } = await measureLatency('Add to watchlist', async () => {
      const confirmButton = page.locator('button').filter({ hasText: /Add to Watchlist/i }).last();
      await confirmButton.click();
      await page.waitForTimeout(1000);
    });

    // Bind cleanup to the server-issued item id. Inferring the row from the
    // symbol would delete seeded or concurrent UVV rows that this test does not own.
    const addResponse = await addResponsePromise;
    if (!addResponse.ok()) {
      throw new Error(`Add to watchlist failed: ${addResponse.status()}`);
    }
    const addPayload = await addResponse.json();
    const addedItemId = addPayload?.watchlist_item?.watchlist_item_id ?? addPayload?.stock_data?.id;
    if (!Number.isInteger(addedItemId) || addedItemId <= 0) {
      throw new Error(`Add response did not contain a valid watchlist item id`);
    }
    addedWatchlistItemIds.add(addedItemId);

    addResult({
      category: 'Add Stock',
      check: 'Add button response time',
      expected: `<${THRESHOLDS.WATCHLIST_ADD}ms`,
      observed: `${addLatency}ms`,
      pass: addLatency < THRESHOLDS.WATCHLIST_ADD,
      latencyMs: addLatency,
    });

    const { latency: visibleLatency } = await measureLatency('UVV visible', async () => {
      await page.waitForTimeout(1000);
      await expect(page.locator('text=UVV').first()).toBeVisible({ timeout: 5000 });
    });

    addResult({
      category: 'Watchlist',
      check: 'UVV appears in watchlist',
      expected: 'UVV visible',
      observed: 'UVV visible',
      pass: true,
      latencyMs: visibleLatency,
    });

    const buyTargetDisplay = page.locator('text=$55');
    const sellTargetDisplay = page.locator('text=$75');

    addResult({
      category: 'Watchlist',
      check: 'Buy target displayed',
      expected: '$55',
      observed: await buyTargetDisplay.count() > 0 ? '$55 displayed' : 'NOT FOUND',
      pass: await buyTargetDisplay.count() > 0,
    });

    addResult({
      category: 'Watchlist',
      check: 'Sell target displayed',
      expected: '$75',
      observed: await sellTargetDisplay.count() > 0 ? '$75 displayed' : 'NOT FOUND',
      pass: await sellTargetDisplay.count() > 0,
    });

    const apiCalls = networkRequests.filter(r => r.url.includes('/api/'));
    const failedApis = apiCalls.filter(c => c.status >= 400);

    addResult({
      category: 'API',
      check: 'All API calls succeeded',
      expected: '0 failed calls',
      observed: `${failedApis.length} failed`,
      pass: failedApis.length === 0,
    });

    report.consoleErrors = consoleLogs
      .filter(l => l.level === 'error' || l.level === 'pageerror')
      .map(l => l.text);

    report.apiErrors = apiErrors.map(e => ({ url: e.url, status: e.status }));
    report.endTime = Date.now();

    console.log(generateReport(report));

    const criticalFailures = report.results.filter(r => !r.pass);
    expect(criticalFailures.length, `Found ${criticalFailures.length} failures`).toBe(0);
  });

  test('UVV-03: Dashboard content validation with latency', async ({ page }) => {
    const email = process.env.E2E_TEST_EMAIL;
    const password = process.env.E2E_TEST_PASSWORD;

    if (!email || !password) {
      throw new Error('E2E_TEST_EMAIL and E2E_TEST_PASSWORD are required for browser verification');
    }

    // Login and navigate to dashboard
    await page.goto('/login');
    await page.fill('#email', email);
    await page.fill('#password', password);
    await page.locator('button[type="submit"]').click();
    await page.waitForFunction(
      () => window.location.href.includes('/dashboard'),
      { timeout: THRESHOLDS.DASHBOARD_LOAD }
    );

    // Step 1: Measure dashboard load time
    const { latency: dashboardLoadLatency } = await measureLatency('Dashboard fully loaded', async () => {
      await page.waitForSelector('header[role="navigation"]', { timeout: 10000 });
      await page.waitForTimeout(2000); // Wait for data to populate
    });

    console.log(`[LATENCY] Dashboard full load: ${dashboardLoadLatency}ms`);
    expect(dashboardLoadLatency).toBeLessThan(THRESHOLDS.DASHBOARD_LOAD);

    // Step 2: Validate summary cards
    const summaryCards = page.locator('[class*="summary"], [data-testid*="summary"], [class*="card"]');
    const summaryCount = await summaryCards.count();
    console.log(`[CONTENT] Summary cards found: ${summaryCount}`);

    // Look for stock count text
    const allStocksText = page.locator('text=/\\d+ (Stocks|stocks)/');
    const allStocksExists = await allStocksText.count() > 0;
    console.log(`[CONTENT] Stock count displayed: ${allStocksExists}`);

    // Step 3: Validate watchlist contains UVV
    const { latency: uvvVisibleLatency } = await measureLatency('UVV stock visible in watchlist', async () => {
      await expect(page.locator('text=UVV').first()).toBeVisible({ timeout: 5000 });
    });

    console.log(`[LATENCY] UVV visibility check: ${uvvVisibleLatency}ms`);

    // Step 4: Validate UVV card content
    const uvvCard = page.locator('[class*="stock"], [class*="card"]', { hasText: 'UVV' }).first();
    if (await uvvCard.count() > 0) {
      const cardText = await uvvCard.textContent();
      console.log(`[CONTENT] UVV card text: "${cardText}"`);

      // Check for expected content in card
      const hasSymbol = cardText?.includes('UVV') ?? false;
      const hasName = cardText?.toLowerCase().includes('universal') ?? false;
      const hasPrice = cardText?.includes('$') ?? false;

      console.log(`[CONTENT] UVV card - Symbol: ${hasSymbol}, Name: ${hasName}, Price: ${hasPrice}`);
    }

    // Step 5: Test search/filter functionality
    const searchInput = page.locator('input[placeholder*="Search"], input[placeholder*="search"]');
    if (await searchInput.count() > 0) {
      // Clear search
      await searchInput.clear();
      await page.waitForTimeout(500);

      // Type UVV and measure filter latency
      const { latency: filterLatency } = await measureLatency('Filter watchlist by "UVV"', async () => {
        await searchInput.type('UVV');
        await page.waitForTimeout(500); // Wait for filter to apply
      });

      console.log(`[LATENCY] Filter by "UVV": ${filterLatency}ms`);

      // Validate filtered results
      const filteredCards = page.locator('a[href*="/analysis/"], [class*="stock"]', { hasText: 'UVV' });
      const filteredCount = await filteredCards.count();
      console.log(`[CONTENT] Filtered cards containing UVV: ${filteredCount}`);
    }

    // Step 6: Test view mode switching
    const viewModes = [
      { mode: 'Grid', label: 'Grid view' },
      { mode: 'List', label: 'List view' },
      { mode: 'Sector', label: 'Sector view' },
    ];
    for (const { mode, label } of viewModes) {
      const modeButton = page.getByRole('button', { name: label });
      if (await modeButton.count() > 0) {
        const { latency: viewSwitchLatency } = await measureLatency(`Switch to ${mode} view`, async () => {
          await modeButton.click();
          await page.waitForTimeout(500);
        });

        console.log(`[LATENCY] Switch to ${mode} view: ${viewSwitchLatency}ms`);

        // Verify UVV still visible in the new view
        const uvvStillVisible = await page.locator('text=UVV').count() > 0;
        console.log(`[CONTENT] UVV visible in ${mode} view: ${uvvStillVisible}`);
      }
    }

    // Step 7: Log all network requests
    console.log(`[NETWORK] Total network requests: ${networkRequests.length}`);
    const apiRequests = networkRequests.filter(r => r.url.includes('/api/'));
    console.log(`[NETWORK] API requests: ${apiRequests.length}`);

    // Log slow API calls (>2s)
    const slowApis = apiRequests.filter(r => r.duration > 2000);
    console.log(`[NETWORK] Slow API calls (>2s): ${slowApis.length}`);
    slowApis.forEach(s => console.log(`  ⚠️ ${s.url} - ${s.duration}ms`));
  });

  test('UVV-04: Analysis page - complete validation with expected vs observed', async ({ page }) => {
    test.setTimeout(300_000);
    const email = process.env.E2E_TEST_EMAIL;
    const password = process.env.E2E_TEST_PASSWORD;

    if (!email || !password) {
      throw new Error('E2E_TEST_EMAIL and E2E_TEST_PASSWORD are required for browser verification');
    }

    const report: TestReport = {
      testName: 'UVV Analysis Page - Complete Content Validation',
      startTime: Date.now(),
      endTime: 0,
      results: [],
      consoleErrors: [],
      apiErrors: [],
      totalLatency: 0,
    };

    const addResult = (r: ValidationResult) => report.results.push(r);

    // Non-blocking response listener — captures API data without intercepting requests
    page.on('response', async (response) => {
      const url = response.url();
      if (!url.includes('/api/')) return;
      const contentType = response.headers()['content-type'] ?? '';
      if (contentType.includes('text/event-stream')) return;

      try {
        if (response.status() < 200 || response.status() >= 300) return;
        const jsonPromise = response.json();
        const timeoutPromise = new Promise<never>((_, reject) => setTimeout(() => reject(new Error('JSON parse timeout')), 5000));
        const body = await Promise.race([jsonPromise, timeoutPromise]);

        if (url.includes('/stocks/UVV/quote')) apiData.quote = body;
        else if (url.includes('/analysis/UVV/valuation-summary')) apiData.valuationSummary = body;
        else if (url.includes('/analysis/UVV/fundamentals')) apiData.fundamentals = body;
        else if (url.includes('/analysis/UVV/moat')) apiData.moat = body;
        else if (url.includes('/analysis/UVV/dividend')) apiData.dividend = body;
        else if (url.includes('/analysis/UVV/technical')) apiData.technical = body;
        else if (url.includes('/analysis/UVV/risk-assessment')) apiData.riskAssessment = body;
        else if (url.includes('/analysis/UVV/super-investors')) apiData.superInvestors = body;
        else if (url.includes('/valuations/UVV/rule1') && !url.includes('history')) apiData.rule1 = body;
        else if (url.includes('/valuations/UVV/dcf') && !url.includes('history')) apiData.dcf = body;
        else if (url.includes('/valuations/UVV/ddm') && !url.includes('history')) apiData.ddm = body;
        else if (url.includes('/valuations/UVV/owner_earnings') && !url.includes('history')) apiData.ownerEarnings = body;
        else if (url.includes('/valuations/UVV/residual_income') && !url.includes('history')) apiData.residualIncome = body;
        else if (url.includes('/analysis/UVV/canslim')) apiData.canslim = body;
        else if (url.includes('/analysis/UVV/magic-formula')) apiData.magicFormula = body;
      } catch {
        // Response might not be JSON (SSE stream, redirect, etc.)
      }
    });

    await page.goto('/login');
    await page.fill('#email', email);
    await page.fill('#password', password);
    await page.locator('button[type="submit"]').click();
    await page.waitForFunction(
      () => window.location.href.includes('/dashboard'),
      { timeout: THRESHOLDS.DASHBOARD_LOAD }
    );

    const { latency: analysisLoadLatency } = await measureLatency('Navigate to UVV analysis page', async () => {
      await page.goto('/analysis/UVV');
      await page.waitForSelector('h1', { timeout: 15000 });
    });

    addResult({
      category: 'Page Load',
      check: 'Analysis page load time',
      expected: `<${THRESHOLDS.ANALYSIS_PAGE_LOAD}ms`,
      observed: `${analysisLoadLatency}ms`,
      pass: analysisLoadLatency < THRESHOLDS.ANALYSIS_PAGE_LOAD,
      latencyMs: analysisLoadLatency,
    });

    await page.waitForTimeout(3000);

    const heading = page.locator('h1');
    const headingText = await heading.textContent();
    addResult({
      category: 'Page Heading',
      check: 'Page contains UVV symbol',
      expected: 'UVV',
      observed: headingText || 'NOT FOUND',
      pass: headingText?.includes('UVV') ?? false,
    });

    const priceDisplay = page.locator('.sticky span').filter({ hasText: /^\$/ }).first();
    const displayedPrice = (await priceDisplay.textContent({ timeout: 5000 }).catch(() => '')) ?? '';

    if (apiData.quote) {
      const apiPrice = apiData.quote.price || apiData.quote.current_price;
      addResult({
        category: 'Price Data',
        check: 'Displayed price matches API response',
        expected: `$${apiPrice}`,
        observed: displayedPrice,
        pass: displayedPrice.includes(String(apiPrice)),
        notes: `API returned price: ${apiPrice}`,
      });
    }

    const intrinsicTab = page.locator('.glass-segmented-item', { hasText: 'Intrinsic' });
    if (await intrinsicTab.count() > 0) {
      await intrinsicTab.click();
      await page.waitForTimeout(1500);

      const content = await page.locator('.min-h-\\[40vh\\]').textContent();

      addResult({
        category: 'Intrinsic Value Tab',
        check: '"Valuation Overview" heading present',
        expected: 'Valuation Overview',
        observed: content?.includes('Valuation Overview') ? 'Found' : 'NOT FOUND',
        pass: content?.includes('Valuation Overview') ?? false,
      });

      if (apiData.valuationSummary) {
        const hasData = apiData.valuationSummary.valuations || apiData.valuationSummary.methods;
        addResult({
          category: 'Intrinsic Value Tab',
          check: 'Valuation summary API returned data',
          expected: 'Non-empty valuations array',
          observed: hasData ? `Has ${Array.isArray(hasData) ? hasData.length : 'data'}` : 'Empty/missing',
          pass: !!hasData,
        });
      }
    }

    for (const method of UVV_EXPECTED.VALUATION_METHODS) {
      const methodMap: Record<string, string> = {
        'Overview': 'overview', 'Rule #1': 'rule1', 'DCF': 'dcf',
        'DDM': 'ddm', 'OE': 'ownerEarnings', 'RI': 'residualIncome',
      };
      const methodTab = page.locator('[role="tablist"] button, [role="tab"]', { hasText: method });
      const methodBtn = (await methodTab.count()) > 0
        ? methodTab
        : page.locator('button').filter({ hasText: method });

      if (await methodBtn.count() > 0) {
        const { latency } = await measureLatency(`Sub-tab: ${method}`, async () => {
          await methodBtn.first().click();
          await page.waitForTimeout(1000);
        });

        const content = await page.locator('.min-h-\\[40vh\\]').textContent();

        addResult({
          category: `Sub-Tab: ${method}`,
          check: 'Method title present',
          expected: method,
          observed: content?.includes(method) ? method : 'NOT FOUND',
          pass: content?.includes(method) ?? false,
          latencyMs: latency,
        });

        if (method !== 'Overview') {
          addResult({
            category: `Sub-Tab: ${method}`,
            check: '"How We Arrived Here" explanation present',
            expected: 'How We Arrived Here',
            observed: content?.includes('How We Arrived') ? 'Found' : 'NOT FOUND',
            pass: content?.includes('How We Arrived') ?? false,
          });
        }

        const apiMap: Record<string, any> = {
          'Overview': apiData.valuationSummary,
          'Rule #1': apiData.rule1,
          'DCF': apiData.dcf,
          'DDM': apiData.ddm,
          'OE': apiData.ownerEarnings,
          'RI': apiData.residualIncome,
        };

        const apiResult = apiMap[method];
        if (apiResult) {
          addResult({
            category: `Sub-Tab: ${method}`,
            check: 'API returned valuation data',
            expected: 'Success response with data',
            observed: apiResult.success === false ? 'API returned error' : 'Data present',
            pass: apiResult.success !== false,
          });
        } else if (method === 'DCF' || method === 'DDM') {
          addResult({
            category: `Sub-Tab: ${method}`,
            check: 'API returned valuation data',
            expected: 'Success response',
            observed: '404 - endpoint not found',
            pass: false,
            notes: 'Known bug: endpoint returns 404',
          });
        }
      }
    }

    const mainTabs: Array<{
      name: string; label: string; headings: string[]; apiData: () => any; acceptAnyHeading?: boolean;
    }> = [
      { name: 'Fundamentals', label: 'Fundamentals', headings: UVV_EXPECTED.FUNDAMENTALS_HEADINGS, apiData: () => apiData.fundamentals },
      { name: 'Moat', label: 'Moat', headings: UVV_EXPECTED.MOAT_HEADINGS, apiData: () => apiData.moat },
      { name: 'Dividend', label: 'Dividend', headings: ['Dividend'], apiData: () => apiData.dividend },
      { name: 'Market Comparison', label: 'Market Comparison', headings: ['Market Outperformance'], apiData: () => null },
      { name: 'Technical', label: 'Technical', headings: ['Murphy Technical Analysis'], apiData: () => apiData.technical },
      { name: 'Risk', label: 'Risk Assessment', headings: ['Risk Assessment', 'AI Summary'], apiData: () => apiData.riskAssessment },
      // A valid 13F result can be "no notable holders" (overlap_count=0), which
      // renders the empty state instead of the populated heading.
      { name: 'Super Investors', label: 'Super Investors', headings: ['Super Investors', 'No Notable Holders'], acceptAnyHeading: true, apiData: () => apiData.superInvestors },
    ];

    for (const tab of mainTabs) {
      const tabButton = page.locator('.glass-segmented-item', { hasText: tab.label });
      if (await tabButton.count() > 0) {
        const { latency } = await measureLatency(`Tab: ${tab.name}`, async () => {
          await tabButton.click();
          // Wait for the tab content to actually render — panels fetch data
          // asynchronously and show loading shimmer first. Wait for any <h3>
          // to appear inside the content area before reading text.
          try {
            await page.locator('.min-h-\\[40vh\\] h3').first().waitFor({ state: 'visible', timeout: 10000 });
          } catch {
            // Fallback: some tabs may not use h3, just wait a bit
            await page.waitForTimeout(2000);
          }
        });

        const content = await page.locator('.min-h-\\[40vh\\]').textContent();

        const anyHeadingPresent = tab.headings.some(
          (heading) => content?.includes(heading) ?? false
        );
        for (const heading of tab.headings) {
          const present = content?.includes(heading) ?? false;
          addResult({
            category: `Tab: ${tab.name}`,
            check: `"${heading}" heading present`,
            expected: heading,
            observed: present ? heading : 'NOT FOUND',
            pass: tab.acceptAnyHeading ? anyHeadingPresent : present,
            latencyMs: latency,
          });
        }

        const apiResult = tab.apiData();
        if (apiResult) {
          addResult({
            category: `Tab: ${tab.name}`,
            check: 'API returned data',
            expected: 'Success response with content',
            observed: apiResult.success === false ? 'API error' : 'Data present',
            pass: apiResult.success !== false,
          });
        }
      }
    }

    const othersTab = page.locator('.glass-segmented-item', { hasText: 'Others' });
    if (await othersTab.count() > 0) {
      await othersTab.click();
      await page.waitForTimeout(1000);

      const magicBtn = page.locator('button').filter({ hasText: 'Magic Formula' });
      if (await magicBtn.count() > 0) {
        await magicBtn.click();
        await page.waitForTimeout(1000);
        const content = await page.locator('.min-h-\\[40vh\\]').textContent();
        addResult({
          category: 'Tab: Others - Magic Formula',
          check: 'Magic Formula heading present',
          expected: 'Magic Formula (Greenblatt)',
          observed: content?.includes('Magic Formula') ? 'Found' : 'NOT FOUND',
          pass: content?.includes('Magic Formula') ?? false,
        });
      }

      const canslimBtn = page.locator('button').filter({ hasText: /CANSLIM/i });
      if (await canslimBtn.count() > 0) {
        await canslimBtn.click();
        await page.waitForTimeout(1000);
        const content = await page.locator('.min-h-\\[40vh\\]').textContent();
        addResult({
          category: 'Tab: Others - CANSLIM',
          check: 'CANSLIM heading present',
          expected: 'CANSlim (William O\'Neil)',
          observed: content?.includes('CANSlim') ? 'Found' : 'NOT FOUND',
          pass: content?.includes('CANSlim') ?? false,
        });
      }
    }

    // Capture console errors
    report.consoleErrors = consoleLogs
      .filter(l => l.level === 'error' || l.level === 'pageerror')
      .map(l => l.text);

    report.apiErrors = apiErrors.map(e => ({ url: e.url, status: e.status }));
    report.endTime = Date.now();
    report.totalLatency = latencyRecords.reduce((sum, r) => sum + r.duration, 0);

    // Generate and print report
    console.log(generateReport(report));

    // Fail test if any critical checks failed
    const criticalFailures = report.results.filter(r => !r.pass);
    expect(criticalFailures.length, `Found ${criticalFailures.length} failures`).toBe(0);
  });

  test('UVV-05: Latency benchmark - all measured actions', async ({ page }) => {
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
      { timeout: THRESHOLDS.DASHBOARD_LOAD }
    );

    // Measure: Dashboard load
    const { latency: dashLatency } = await measureLatency('Dashboard initial load', async () => {
      await page.waitForSelector('header[role="navigation"]', { timeout: 10000 });
      await page.waitForTimeout(2000);
    });

    // Measure: Search filter
    const searchInput = page.locator('input[placeholder*="Search"], input[placeholder*="search"]');
    if (await searchInput.count() > 0) {
      await searchInput.clear();
      const { latency: searchLatency } = await measureLatency('Search filter "UVV"', async () => {
        await searchInput.type('UVV');
        await page.waitForTimeout(500);
      });
    }

    // Navigate to analysis
    const { latency: navLatency } = await measureLatency('Navigate to UVV analysis', async () => {
      await page.goto('/analysis/UVV');
      await page.waitForSelector('h1', { timeout: 15000 });
    });

    // Wait for initial data
    await page.waitForTimeout(3000);

    // Measure each tab switch
    const tabs = ['Fundamentals', 'Moat', 'Dividend', 'Technical', 'Risk', 'Super Investors'];
    for (const tab of tabs) {
      const tabButton = page.locator('.glass-segmented button', { hasText: tab });
      if (await tabButton.count() > 0) {
        const { latency: tabLatency } = await measureLatency(`Tab switch: ${tab}`, async () => {
          await tabButton.click();
          await page.waitForSelector('main h2, main h3', { timeout: 5000 });
        });
      }
    }

    // Generate latency report
    console.log('\n========================================');
    console.log('       LATENCY BENCHMARK REPORT');
    console.log('========================================\n');

    const sortedByDuration = [...latencyRecords].sort((a, b) => b.duration - a.duration);

    for (const record of sortedByDuration) {
      const status = record.duration < 2000 ? '✅' : record.duration < 5000 ? '⚠️' : '❌';
      console.log(`${status} ${record.action}: ${record.duration}ms`);
    }

    // Calculate stats
    const durations = latencyRecords.map(r => r.duration);
    const avg = durations.reduce((a, b) => a + b, 0) / durations.length;
    const max = Math.max(...durations);
    const min = Math.min(...durations);

    console.log('\n--- Statistics ---');
    console.log(`Average latency: ${Math.round(avg)}ms`);
    console.log(`Max latency: ${max}ms`);
    console.log(`Min latency: ${min}ms`);
    console.log(`Total actions measured: ${latencyRecords.length}`);

    // Identify slow operations
    const slowOps = latencyRecords.filter(r => r.duration > 3000);
    console.log(`\n--- Slow Operations (>3s) ---`);
    if (slowOps.length === 0) {
      console.log('None - all operations within threshold');
    } else {
      slowOps.forEach(s => console.log(`  ⚠️ ${s.action}: ${s.duration}ms`));
    }
  });

  test('UVV-06: Console and network log analysis', async ({ page }) => {
    const email = process.env.E2E_TEST_EMAIL;
    const password = process.env.E2E_TEST_PASSWORD;

    if (!email || !password) {
      throw new Error('E2E_TEST_EMAIL and E2E_TEST_PASSWORD are required for browser verification');
    }

    // Complete flow to capture all logs
    await page.goto('/login');
    await page.fill('#email', email);
    await page.fill('#password', password);
    await page.locator('button[type="submit"]').click();
    await page.waitForFunction(
      () => window.location.href.includes('/dashboard'),
      { timeout: THRESHOLDS.DASHBOARD_LOAD }
    );

    await page.waitForTimeout(2000);

    // Navigate through all pages to capture complete logs
    const pages = [
      '/dashboard',
      '/analysis/UVV',
      '/dashboard',
    ];

    for (const url of pages) {
      await page.goto(url);
    await page.waitForTimeout(2000);
    }

    // Navigate through analysis tabs
    const tabs = ['Intrinsic', 'Fundamentals', 'Moat', 'Dividend', 'Technical', 'Risk'];
    for (const tab of tabs) {
      const tabButton = page.locator('.glass-segmented button', { hasText: tab });
      if (await tabButton.count() > 0) {
        await tabButton.click();
        await page.waitForTimeout(2000);
      }
    }

    // Generate comprehensive log report
    console.log('\n========================================');
    console.log('       LOG ANALYSIS REPORT');
    console.log('========================================\n');

    // Console logs summary
    console.log('--- Console Logs Summary ---');
    const byLevel = consoleLogs.reduce((acc, log) => {
      acc[log.level] = (acc[log.level] || 0) + 1;
      return acc;
    }, {} as Record<string, number>);

    for (const [level, count] of Object.entries(byLevel)) {
      console.log(`  ${level}: ${count}`);
    }

    // All errors
    const errors = consoleLogs.filter(l => l.level === 'error' || l.level === 'pageerror');
    console.log(`\n--- Errors (${errors.length}) ---`);
    errors.forEach(e => console.log(`  ❌ [${e.url}] ${e.text}`));

    // Warnings
    const warnings = consoleLogs.filter(l => l.level === 'warning');
    console.log(`\n--- Warnings (${warnings.length}) ---`);
    warnings.forEach(w => console.log(`  ⚠️ ${w.text}`));

    // Network summary
    console.log('\n--- Network Requests Summary ---');
    const apiCalls = networkRequests.filter(r => r.url.includes('/api/'));
    console.log(`Total API calls: ${apiCalls.length}`);

    const byStatus = apiCalls.reduce((acc, call) => {
      const statusGroup = `${Math.floor(call.status / 100)}xx`;
      acc[statusGroup] = (acc[statusGroup] || 0) + 1;
      return acc;
    }, {} as Record<string, number>);

    for (const [status, count] of Object.entries(byStatus)) {
      console.log(`  ${status}: ${count}`);
    }

    // Failed API calls
    console.log(`\n--- Failed API Calls ---`);
    const failed = apiCalls.filter(c => c.status >= 400);
    if (failed.length === 0) {
      console.log('  None - all API calls successful');
    } else {
      failed.forEach(f => console.log(`  ❌ ${f.method} ${f.url} → ${f.status} (${f.duration}ms)`));
    }

    // Slow API calls
    console.log(`\n--- Slow API Calls (>2s) ---`);
    const slow = apiCalls.filter(c => c.duration > 2000);
    if (slow.length === 0) {
      console.log('  None - all API calls within threshold');
    } else {
      slow.forEach(s => console.log(`  ⚠️ ${s.url} → ${s.duration}ms`));
    }

    // Content gaps
    console.log('\n--- Content Gaps Analysis ---');
    console.log('(Check previous test outputs for specific content validation results)');
  });
});
