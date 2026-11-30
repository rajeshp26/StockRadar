import { test, expect, type Page } from '@playwright/test';

/* ============================================================================
 * Portfolio Overview — Combined "Sector & Asset Classes" allocation card (E2E)
 * ============================================================================
 *
 * Exercises AllocationOverviewCard (the animated sector + asset-class donut
 * card) through the hierarchical `types` data path — 15 rows across Stocks
 * (12 sectors) + ETFs (3 sectors, incl. an Unknown bucket and a 0.0-weight
 * row). Verifies:
 *   - header / metrics strip (Total value + one chip per asset class)
 *   - donut slice count excludes zero-weight rows
 *   - the table renders ALL rows (incl. the 0.0% one) in a fixed-height
 *     scrollable container
 *   - hover → center bubble updates, tooltip appears, other slices dim
 *   - zero page/console errors (guards the formatCurrency RangeError
 *     regression: min>max fraction digits would throw on first slice render)
 *
 * Run: npx playwright test portfolio-allocation-overview.spec.ts --project=chromium
 * Prereqs: web dev server on :3000, backend on :8001, valid e2e auth state.
 * ========================================================================== */

// Mock mirrors the REAL /portfolio/allocation payload semantics exactly:
//   types[].weight          = share of the PORTFOLIO (Stocks 88.0 + ETFs 12.0 = 100)
//   types[].sectors[].weight = share WITHIN that type only (each type sums to 100)
// Displayed percentages are the normalized portfolio share (typeShare x withinType/100),
// so e.g. "ETFs / Unknown" must render 12.0 x 0.94 = 11.3%, never the raw 94.0%.
// This catches the Top-5 > 100% bug and the plural-vs-singular type-key bug.
const STOCK_SECTORS = [
    { segment: 'Technology', value: 36907, weight: 21.0, count: 2, gain_loss: 10000 },
    { segment: 'Financial Services', value: 33039, weight: 18.0, count: 3, gain_loss: 5500 },
    { segment: 'Communication Services', value: 30212, weight: 16.0, count: 1, gain_loss: 2200 },
    { segment: 'Consumer Defensive', value: 29563, weight: 14.0, count: 1, gain_loss: 1834 },
    { segment: 'Healthcare', value: 12100, weight: 9.0, count: 1, gain_loss: -500 },
    { segment: 'Industrials', value: 7113, weight: 7.0, count: 1, gain_loss: 912 },
    { segment: 'Consumer Cyclical', value: 4841, weight: 5.0, count: 1, gain_loss: -233 },
    { segment: 'Utilities', value: 3973, weight: 3.5, count: 1, gain_loss: 301 },
    { segment: 'Energy', value: 3334, weight: 2.5, count: 1, gain_loss: 444 },
    { segment: 'Basic Materials', value: 3235, weight: 2.0, count: 1, gain_loss: 122 },
    { segment: 'Real Estate', value: 1475, weight: 1.5, count: 1, gain_loss: 88 },
    { segment: 'Miscellaneous', value: 204, weight: 0.5, count: 1, gain_loss: 12 },
];

const ETF_SECTORS = [
    { segment: 'Unknown', value: 21894, weight: 94.0, count: 2, gain_loss: 311 },
    { segment: 'Financial Services', value: 958, weight: 6.0, count: 1, gain_loss: -77 },
    { segment: 'Healthcare', value: 9, weight: 0.0, count: 1, gain_loss: 3 },
];

// Real backend uses SINGULAR type keys: 'stock' / 'etf' (plural 'stocks' matchers read 0.0%)
const ALLOCATION_TYPES = [
    {
        type: 'stock', type_label: 'Stocks',
        value: 165996, weight: 88.0, count: 12, gain_loss: 21600,
        sectors: STOCK_SECTORS,
    },
    {
        type: 'etf', type_label: 'ETFs',
        value: 22861, weight: 12.0, count: 3, gain_loss: 237,
        sectors: ETF_SECTORS,
    },
];

const ALLOCATION_SEGMENTS = [
    ...STOCK_SECTORS.map((s) => ({ segment: s.segment, value: s.value, weight: s.weight, count: s.count, gain_loss: s.gain_loss })),
    ...ETF_SECTORS.map((s) => ({ segment: s.segment, value: s.value, weight: s.weight, count: s.count, gain_loss: s.gain_loss })),
];

// 15 rows, 14 positive-weight slices, total $188,857
const TOTAL_VALUE = 188857;
const STOCKS_PCT = '88.0%';
const ETFS_PCT = '12.0%';

// /portfolio/overview bundle — required by the shell's KPI cards
const OVERVIEW_BODY = {
    success: true,
    net_worth: TOTAL_VALUE,
    total_cost_basis: 150000,
    total_gain_loss: 38857,
    total_gain_loss_pct: 25.9,
    ytd_dividends: 1874.35,
    total_holdings_count: 15,
    accounts_count: 2,
    top_holdings: [],
    account_breakdown: [
        { account_id: 1, account_name: 'TFSA', account_type: 'TFSA', brokerage_name: 'Wealthsimple', holdings_count: 12, total_value: 160000, total_cost: 130000, gain_loss: 30000, gain_loss_pct: 23.08, value_currency: 'CAD' },
    ],
    value_currency: 'USD',
};

async function mockPortfolioApis(page: Page) {
    await page.route('**/api/proxy/portfolio/accounts', (route) =>
        route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({
            accounts: [
                { account_id: 1, account_name: 'TFSA', account_type: 'TFSA', account_external_id: 'ext-1', brokerage_name: 'Wealthsimple', brokerage_code: 'WS', currency: 'CAD', is_active: true, created_at: '2024-01-01', last_import_at: '2026-05-26', holdings_count: 12, total_value: 160000, total_cost: 130000 },
            ],
        }) }));

    await page.route('**/api/proxy/portfolio/dashboard', (route) =>
        route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({
            accounts: [],
            overview: { total_value: TOTAL_VALUE, total_cost_basis: 150000, total_gain_loss: 38857, total_gain_loss_pct: 25.9, ytd_dividends: 1874.35, holdings_count: 15, accounts_count: 2, value_currency: 'USD' },
        }) }));

    await page.route('**/api/proxy/portfolio/overview*', (route) =>
        route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(OVERVIEW_BODY) }));

    await page.route('**/api/proxy/portfolio/performance*', (route) => {
        if (route.request().url().includes('compare')) {
            route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ success: true, period: '1Y', portfolio: [{ date: '2026-01-01', value: 150000 }], benchmarks: [] }) });
        } else {
            route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ success: true, period: '1Y', snapshots: [{ date: '2026-01-01', value: 150000, cost_basis: 130000, net_deposits: 0 }], total_return: 38857, total_return_pct: 25.9, best_day: null, worst_day: null }) });
        }
    });

    // The combined card reads the hierarchical `types` payload
    await page.route('**/api/proxy/portfolio/allocation*', (route) =>
        route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({
            success: true,
            group_by: 'sector',
            segments: ALLOCATION_SEGMENTS,
            types: ALLOCATION_TYPES,
            total_value: TOTAL_VALUE,
        }) }));

    await page.route('**/api/proxy/benchmarks*', (route) =>
        route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ success: true, benchmarks: [] }) }));
}

test.describe('Portfolio Overview — Combined Sector & Asset Classes card', () => {
    let pageErrors: string[] = [];
    let consoleErrors: string[] = [];

    test.beforeEach(async ({ page }) => {
        pageErrors = [];
        consoleErrors = [];
        page.on('pageerror', (err) => pageErrors.push(`pageerror: ${err.message}`));
        page.on('console', (msg) => {
            if (msg.type() === 'error') consoleErrors.push(`console: ${msg.text()}`);
        });
        await mockPortfolioApis(page);
    });

    const card = (page: Page) =>
        page.locator('.glass-panel').filter({
            has: page.getByRole('heading', { name: 'Sector & Asset Classes' }),
        });

    // Center bubble of the donut (contains kicker + value + subline)
    const bubble = (page: Page) => card(page).locator('div[class*="inset-[27.5%]"]');

    const donut = (page: Page) =>
        card(page).getByRole('img', { name: 'Donut chart of sector and asset class allocation' });

    test('AOC-E2E-01: Card header, metrics strip, donut slices and full row lists render', async ({ page }) => {
        await page.goto('/portfolio?tab=overview', { waitUntil: 'domcontentloaded' });

        await expect(card(page)).toBeVisible({ timeout: 20000 });
        await expect(page.getByRole('heading', { name: 'Sector & Asset Classes' })).toBeVisible();
        await expect(page.getByText('Animated allocation')).toBeVisible();
        await expect(page.getByText('Sorted by weight')).toBeVisible();

        // Metrics strip — chip values are unique page-wide
        await expect(page.getByText('$188,857').first()).toBeVisible();
        await expect(page.getByText(STOCKS_PCT, { exact: true })).toBeVisible();
        await expect(page.getByText(ETFS_PCT, { exact: true })).toBeVisible();

        // Donut: 14 slices (15 rows minus the 0.0% ETF Healthcare row)
        await expect(donut(page)).toBeVisible();
        await expect(donut(page).locator('path[aria-label]')).toHaveCount(14);

        // Slice aria-label carries type, portfolio-share weight and value
        const techSlice = donut(page).locator('path[aria-label^="Stocks Technology"]');
        await expect(techSlice).toHaveCount(1);
        await expect(techSlice).toHaveAttribute('aria-label', 'Stocks Technology, 18.5%, $36,907');

        // Portfolio shares are normalized: ETFs / Unknown renders 11.3% (= 12.0 x 0.94),
        // not the raw within-type 94.0% — guards the Top-5 > 100% bug
        await expect(
            page.getByRole('row', { name: /Unknown ETFs/ }).getByText('11.3%', { exact: true })
        ).toBeVisible();

        // Table renders ALL 15 rows, including the zero-weight one
        await expect(card(page).locator('tbody tr')).toHaveCount(15);

        // Default center bubble state
        await expect(bubble(page).getByText('Hover a slice or row')).toBeVisible();
        await expect(bubble(page).getByText('$188,857')).toBeVisible();
    });

    test('AOC-E2E-02: Table is a fixed-size scroll container holding all rows', async ({ page }) => {
        await page.goto('/portfolio?tab=overview', { waitUntil: 'domcontentloaded' });
        await expect(card(page)).toBeVisible({ timeout: 20000 });

        const scrollers = card(page).locator('.styled-scrollbar');
        await expect(scrollers).toHaveCount(1); // the table (the legend list is gone)

        // The table container must actually scroll (content exceeds the fixed height)
        const scrollState = await scrollers.evaluateAll((els) =>
            els.map((el) => ({
                scrollable: el.scrollHeight > el.clientHeight,
                clientHeight: el.clientHeight,
            }))
        );
        expect(scrollState[0].scrollable).toBe(true); // table
        // Fixed table max-height: max-h-[440px]
        expect(scrollState[0].clientHeight).toBeLessThanOrEqual(441);

        // Sticky header: the "Sector / Weight / Value / Exposure" row stays pinned
        // at the top of the scroll container while only the body rows move.
        const scrollerBox = await scrollers.first().boundingBox();
        const headerBoxBefore = await card(page).locator('thead').boundingBox();
        expect(Math.abs(headerBoxBefore!.y - scrollerBox!.y)).toBeLessThan(2);

        await scrollers.evaluateAll((els) => {
            for (const el of els) el.scrollTop = el.scrollHeight;
        });
        await expect(card(page).locator('tbody tr').last().getByText('0.0%', { exact: true })).toBeVisible({ timeout: 5000 });
        const headerBoxAfter = await card(page).locator('thead').boundingBox();
        expect(Math.abs(headerBoxAfter!.y - scrollerBox!.y)).toBeLessThan(2);
        await expect(card(page).locator('thead', { hasText: 'Sector' })).toBeVisible();
        await expect(card(page).locator('thead', { hasText: 'Weight' })).toBeVisible();
        await expect(card(page).locator('thead', { hasText: 'Value' })).toBeVisible();
        await expect(card(page).locator('thead', { hasText: 'Exposure' })).toBeVisible();
    });

    test('AOC-E2E-03: Hovering a slice updates the center bubble, shows the tooltip and dims others', async ({ page }) => {
        await page.goto('/portfolio?tab=overview', { waitUntil: 'domcontentloaded' });
        await expect(card(page)).toBeVisible({ timeout: 20000 });

        const techSlice = donut(page).locator('path[aria-label^="Stocks Technology"]');
        await techSlice.hover();

        // Center bubble shows the hovered row's type, weight and value
        await expect(bubble(page).getByText('Technology • $36,907')).toBeVisible();
        await expect(bubble(page).getByText('18.5%', { exact: true })).toBeVisible();
        await expect(bubble(page).getByText('Stocks', { exact: true })).toBeVisible();

        // Tooltip renders Weight / Value / Gain / Loss (+$10,000 for Technology)
        await expect
            .poll(() => page.evaluate(() => document.body.innerText), { timeout: 5000 })
            .toContain('Gain / Loss');
        const bodyText = await page.evaluate(() => document.body.innerText);
        expect(bodyText).toContain('+$10,000');

        // Active slice stays at opacity 1; the other 13 dim to 0.22
        await expect
            .poll(
                async () => {
                    const opacities = await donut(page)
                        .locator('path[aria-label]')
                        .evaluateAll((els) => els.map((el) => Number(getComputedStyle(el).opacity).toFixed(2)));
                    return {
                        ones: opacities.filter((o) => o === '1.00').length,
                        dimmed: opacities.filter((o) => o === '0.22').length,
                    };
                },
                { timeout: 5000, message: 'One slice highlighted, 13 dimmed' }
            )
            .toEqual({ ones: 1, dimmed: 13 });

        // Leaving the stage resets the bubble and the dimming
        await page.mouse.move(2, 2);
        await expect(bubble(page).getByText('Hover a slice or row')).toBeVisible({ timeout: 5000 });
        await expect
            .poll(
                async () => {
                    const opacities = await donut(page)
                        .locator('path[aria-label]')
                        .evaluateAll((els) => els.map((el) => Number(getComputedStyle(el).opacity).toFixed(2)));
                    return opacities.filter((o) => o === '1.00').length;
                },
                { timeout: 5000 }
            )
            .toBe(14);
    });

    test('AOC-E2E-04: Card animates and renders with zero page/console errors', async ({ page }) => {
        await page.goto('/portfolio?tab=overview', { waitUntil: 'domcontentloaded' });
        await expect(card(page)).toBeVisible({ timeout: 20000 });

        // Exercise the interactions and scroll areas (waits out animations).
        // Hover the table row rather than the slice: small mid-donut slices
        // have bounding-box centers inside the hole, which pixel-hover misses.
        await page.getByRole('row', { name: /Unknown ETFs/ }).hover();
        await expect(bubble(page).getByText('Unknown • $21,894')).toBeVisible();
        const scrollers = card(page).locator('.styled-scrollbar');
        await scrollers.evaluateAll((els) => {
            for (const el of els) el.scrollTop = el.scrollHeight;
        });
        await card(page).locator('tbody tr').last().hover();
        await page.waitForTimeout(1500);

        // formatCurrency RangeError (min>max fraction digits) would surface here
        expect(pageErrors).toEqual([]);
        expect(consoleErrors).toEqual([]);
    });

    test('AOC-E2E-05: Arbitrary asset classes (Crypto, Cash) render as dynamic metric chips', async ({ page }) => {
        // A normal portfolio holds more than stocks/ETFs. The metric chips must be
        // derived from the payload's type keys, not hard-coded to Stocks/ETFs.
        await page.route('**/api/proxy/portfolio/allocation*', (route) =>
            route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({
                success: true,
                group_by: 'sector',
                segments: [],
                types: [
                    { type: 'stock', type_label: 'Stocks', value: 131600, weight: 70.0, count: 10, gain_loss: 20000, sectors: [{ segment: 'Technology', value: 131600, weight: 100.0, count: 10, gain_loss: 20000 }] },
                    { type: 'etf', type_label: 'ETFs', value: 37600, weight: 20.0, count: 4, gain_loss: 1000, sectors: [{ segment: 'Unknown', value: 37600, weight: 100.0, count: 4, gain_loss: 1000 }] },
                    { type: 'crypto', type_label: 'Crypto', value: 15040, weight: 8.0, count: 3, gain_loss: -500, sectors: [{ segment: 'Bitcoin', value: 15040, weight: 100.0, count: 3, gain_loss: -500 }] },
                    { type: 'cash', type_label: 'Cash', value: 3760, weight: 2.0, count: 1, gain_loss: 0, sectors: [{ segment: 'Cash', value: 3760, weight: 100.0, count: 1, gain_loss: 0 }] },
                ],
                total_value: 188000,
            }) }));

        await page.goto('/portfolio?tab=overview', { waitUntil: 'domcontentloaded' });
        await expect(card(page)).toBeVisible({ timeout: 20000 });

        // One chip per asset class, named from the payload, with portfolio shares
        const metricsStrip = card(page).getByTestId('assets-metrics');
        await expect(metricsStrip.getByText('Stocks', { exact: true })).toBeVisible();
        await expect(metricsStrip.getByText('70.0%', { exact: true })).toBeVisible();
        await expect(metricsStrip.getByText('ETFs', { exact: true })).toBeVisible();
        await expect(metricsStrip.getByText('20.0%', { exact: true })).toBeVisible();
        await expect(metricsStrip.getByText('Crypto', { exact: true })).toBeVisible();
        await expect(metricsStrip.getByText('8.0%', { exact: true })).toBeVisible();
        await expect(metricsStrip.getByText('Cash', { exact: true })).toBeVisible();
        await expect(metricsStrip.getByText('2.0%', { exact: true })).toBeVisible();

        // Donut renders all four rows with normalized portfolio shares
        await expect(donut(page).locator('path[aria-label]')).toHaveCount(4);
        await expect(donut(page).locator('path[aria-label^="Crypto Bitcoin"]')).toHaveAttribute(
            'aria-label',
            'Crypto Bitcoin, 8.0%, $15,040'
        );

        expect(pageErrors).toEqual([]);
        expect(consoleErrors).toEqual([]);
    });
});