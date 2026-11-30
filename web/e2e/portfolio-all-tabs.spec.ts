import { test, expect, type Page } from '@playwright/test';

async function mockPortfolioApis(page: Page) {
  // Accounts list — used by the shell's account selector data source
  await page.route('**/api/proxy/portfolio/accounts', (route) =>
    route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({
      accounts: [
        { account_id: 1, account_name: 'TFSA', account_type: 'TFSA', account_external_id: 'ext-1', brokerage_name: 'Wealthsimple', brokerage_code: 'WS', currency: 'CAD', is_active: true, created_at: '2024-01-01', last_import_at: '2026-05-26', holdings_count: 5, total_value: 40000, total_cost: 30000 },
        { account_id: 2, account_name: 'RRSP', account_type: 'RRSP', account_external_id: 'ext-2', brokerage_name: 'Wealthsimple', brokerage_code: 'WS', currency: 'CAD', is_active: true, created_at: '2024-01-01', last_import_at: '2026-05-26', holdings_count: 4, total_value: 25000, total_cost: 20000 },
      ],
    }) }));

  // Dashboard bundle — still consumed by PortfolioTabShell for the account
  // list feeding AccountNavDropdown. KPI cards no longer read dashboard
  // overview; they come from /portfolio/overview (see below).
  await page.route('**/api/proxy/portfolio/dashboard', (route) =>
    route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({
      accounts: [
        { account_id: 1, account_name: 'TFSA', account_type: 'TFSA', brokerage_name: 'Wealthsimple', currency: 'CAD', holdings_count: 5, total_value: 40000, total_cost: 30000, gain_loss: 10000, gain_loss_pct: 33.33 },
        { account_id: 2, account_name: 'RRSP', account_type: 'RRSP', brokerage_name: 'Wealthsimple', currency: 'CAD', holdings_count: 4, total_value: 25000, total_cost: 20000, gain_loss: 5000, gain_loss_pct: 25.00 },
      ],
      overview: { total_value: 80432.50, total_cost_basis: 61200.00, total_gain_loss: 19232.50, total_gain_loss_pct: 31.42, ytd_dividends: 1874.35, holdings_count: 12, accounts_count: 3, value_currency: 'USD' },
    }) }));

  // Overview bundle — the KPI cards ("Total Value", "Total Gain/Loss", etc.)
  // now render from /portfolio/overview (PortfolioOverview type).
  await page.route('**/api/proxy/portfolio/overview*', (route) =>
    route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({
      success: true,
      net_worth: 80432.50,
      total_cost_basis: 61200.00,
      total_gain_loss: 19232.50,
      total_gain_loss_pct: 31.42,
      ytd_dividends: 1874.35,
      total_holdings_count: 12,
      accounts_count: 3,
      top_holdings: [
        { company_id: 1, symbol: 'AAPL', company_name: 'Apple Inc.', quantity: 50, current_price: 180.50, current_value: 9025.00, total_cost: 7500.00, unrealized_gain_loss: 1525.00, unrealized_gain_loss_pct: 20.33, value_currency: 'USD' },
        { company_id: 2, symbol: 'GOOGL', company_name: 'Alphabet Inc.', quantity: 30, current_price: 175.20, current_value: 5256.00, total_cost: 4200.00, unrealized_gain_loss: 1056.00, unrealized_gain_loss_pct: 25.14, value_currency: 'USD' },
      ],
      account_breakdown: [
        { account_id: 1, account_name: 'TFSA', account_type: 'TFSA', brokerage_name: 'Wealthsimple', holdings_count: 5, total_value: 40000, total_cost: 30000, gain_loss: 10000, gain_loss_pct: 33.33, value_currency: 'CAD' },
        { account_id: 2, account_name: 'RRSP', account_type: 'RRSP', brokerage_name: 'Wealthsimple', holdings_count: 4, total_value: 25000, total_cost: 20000, gain_loss: 5000, gain_loss_pct: 25.00, value_currency: 'CAD' },
      ],
      value_currency: 'USD',
    }) }));

  await page.route('**/api/proxy/portfolio/performance*', (route) => {
    if (route.request().url().includes('compare'))
      route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ success: true, period: '1Y', portfolio: [{ date: '2025-06-01', value: 70000 }], benchmarks: [{ symbol: '^GSPC', name: 'S&P 500', data: [{ date: '2025-06-01', value: 100000 }] }] }) });
    else
      route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ success: true, period: '1Y', snapshots: [{ date: '2025-06-01', value: 70000, cost_basis: 60000, net_deposits: 0 }], total_return: 19232.50, total_return_pct: 31.42, best_day: null, worst_day: null }) });
  });

  // AllocationDonutCard renders on the Overview tab
  await page.route('**/api/proxy/portfolio/allocation*', (route) =>
    route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ success: true, group_by: 'sector', segments: [{ segment: 'Technology', value: 50000, weight: 62.5, count: 2, gain_loss: 10000 }, { segment: 'Energy', value: 30000, weight: 37.5, count: 1, gain_loss: -2000 }], total_value: 80000 }) }));

  // Risk tab — RiskPanel fires all five risk endpoints on mount
  await page.route('**/api/proxy/portfolio/risk-metrics*', (route) =>
    route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({
      success: true, period: '1Y',
      variance: 0.0225, std_deviation: 0.15, sharpe_ratio: 1.35, sortino_ratio: 1.8,
      max_drawdown: -0.18, max_drawdown_pct: -0.18, value_at_risk_95: -0.021, value_at_risk_99: -0.035,
      conditional_var_95: -0.028, downside_deviation: 0.11, total_return_pct: 0.3142,
      tracking_error: 0.05, information_ratio: 0.6, beta: 0.95, alpha: 0.02,
    }) }));

  await page.route('**/api/proxy/portfolio/drawdown*', (route) =>
    route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({
      success: true, period: '1Y',
      drawdowns: [{ date: '2026-01-15', drawdown: -0.18 }],
      max_drawdown: -0.18, max_drawdown_pct: -0.18, max_drawdown_start: '2026-01-01', max_drawdown_end: '2026-01-15', max_drawdown_recovery: null, avg_drawdown: -0.08,
    }) }));

  await page.route('**/api/proxy/portfolio/efficient-frontier*', (route) =>
    route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({
      success: true, frontier: [{ volatility: 0.1, return_: 0.15, sharpe: 1.2 }],
    }) }));

  await page.route('**/api/proxy/portfolio/risk-contribution*', (route) =>
    route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({
      success: true, contributions: [{ symbol: 'AAPL', name: 'Apple Inc.', contribution: 0.35 }],
    }) }));

  await page.route('**/api/proxy/portfolio/market-exposure*', (route) =>
    route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({
      success: true, r_squared: 0.72, beta: 0.95,
    }) }));

  // Transactions tab — both hooks fetch when no single account is selected,
  // so mock the aggregate list too
  await page.route('**/api/proxy/portfolio/transactions*', (route) =>
    route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ account_id: 1, transactions: [{ transaction_id: 5001, transaction_date: '2026-03-15', settlement_date: '2026-03-17', activity_type: 'Trade', activity_sub_type: 'BUY', symbol: 'AAPL', security_name: 'APPLE INC', quantity: 10, unit_price: 175.00, commission: 0, net_cash_amount: -1750.00, currency: 'USD' }, { transaction_id: 5002, transaction_date: '2026-02-20', settlement_date: '2026-02-22', activity_type: 'Trade', activity_sub_type: 'SELL', symbol: 'MSFT', security_name: 'MICROSOFT CORP', quantity: 5, unit_price: 410.00, commission: 0, net_cash_amount: 2050.00, currency: 'USD' }], total_count: 2 }) }));

  await page.route('**/api/proxy/portfolio/accounts/1/transactions*', (route) =>
    route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ account_id: 1, transactions: [{ transaction_id: 5001, transaction_date: '2026-03-15', settlement_date: '2026-03-17', activity_type: 'Trade', activity_sub_type: 'BUY', symbol: 'AAPL', security_name: 'APPLE INC', quantity: 10, unit_price: 175.00, commission: 0, net_cash_amount: -1750.00, currency: 'USD' }, { transaction_id: 5002, transaction_date: '2026-02-20', settlement_date: '2026-02-22', activity_type: 'Trade', activity_sub_type: 'SELL', symbol: 'MSFT', security_name: 'MICROSOFT CORP', quantity: 5, unit_price: 410.00, commission: 0, net_cash_amount: 2050.00, currency: 'USD' }], total_count: 2 }) }));

  await page.route('**/api/proxy/portfolio/accounts/1/dividends', (route) =>
    route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ account_id: 1, current_year_total: 1874.35, monthly_summaries: [{ fiscal_year: 2026, fiscal_month: 1, payment_count: 3, total_amount: 450.00, paying_companies: 2 }, { fiscal_year: 2026, fiscal_month: 2, payment_count: 2, total_amount: 320.50, paying_companies: 2 }] }) }));

  await page.route('**/api/proxy/portfolio/accounts/1/dividend-history', (route) =>
    route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ success: true, account_id: 1, dividends: [{ dividend_id: 101, symbol: 'AAPL', company_name: 'Apple Inc.', payment_date: '2026-02-15', amount: 95.00, shares_held: 50, amount_per_share: 1.90, account_name: 'TFSA', account_type: 'TFSA' }], total_count: 12, current_year_total: 1874.35 }) }));

  // DividendsTab fires four dashboard endpoints sharing the /dividends prefix:
  // summary, upcoming, holdings, and the base /dividends list. Each needs its own
  // response shape, so branch on the URL path segment after /dividends.
  // NOTE: the glob must end in '**' (not '*') so it spans the extra path segments
  // in /dividends/summary, /dividends/upcoming and /dividends/holdings.
  await page.route('**/api/proxy/portfolio/dividends**', (route) => {
    const url = route.request().url();
    if (url.includes('/summary'))
      route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({
          trailing_12m_income: 4520.50,
          forward_annual_estimate: 4800.00,
          ytd_dividends: 1874.35,
          forward_yield_on_cost: 4.25,
          avg_monthly_trailing: 376.71,
          avg_monthly_forward: 400.00,
          portfolio_growth_5yr: { value: 8.5, coverage_pct: 80 },
          portfolio_safety: { value: 72.5, coverage_pct: 90 },
          goal_progress: { monthly_income: 376.71, monthly_goal: 500 }
        })
      });
    else if (url.includes('/upcoming'))
      route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify([]) });
    else if (url.includes('/holdings'))
      route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify([]) });
    else
      route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ account_id: 1, current_year_total: 1874.35, monthly_summaries: [{ fiscal_year: 2026, fiscal_month: 1, payment_count: 3, total_amount: 450.00, paying_companies: 2 }, { fiscal_year: 2026, fiscal_month: 2, payment_count: 2, total_amount: 320.50, paying_companies: 2 }] }) });
  });

  await page.route('**/api/proxy/benchmarks*', (route) =>
    route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ success: true, benchmarks: [{ symbol: '^GSPC', name: 'S&P 500', category: 'US Large Cap' }] }) }));
}

test.describe('Portfolio — all tabs E2E', () => {

  test.beforeEach(async ({ page }) => {
    await mockPortfolioApis(page);
  });

  test('Overview tab renders summary cards from /portfolio/overview', async ({ page }) => {
    await page.goto('/portfolio?tab=overview', { waitUntil: 'domcontentloaded' });
    await expect(page.getByRole('heading', { name: 'Portfolio', exact: true })).toBeVisible({ timeout: 20000 });
    // Account selector is a Radix Select (AccountNavDropdown); the trigger shows
    // "All Accounts" when no account filter is applied
    await expect(page.getByLabel('Select account')).toContainText('All Accounts');
    // KPI cards render from the overview bundle (net_worth = 80432.50 USD);
    // exact match — the new combined allocation card also shows a lowercase
    // "Total value" metric in its metrics strip and center bubble.
    await expect(page.getByText('Total Value', { exact: true })).toBeVisible();
    await expect(page.getByText('$80,432.50')).toBeVisible();
    // Combined allocation card renders on the Overview tab (legend + table row)
    await expect(page.getByText('Technology').first()).toBeVisible();
    // Account Breakdown card renders from overview.account_breakdown
    await expect(page.getByText('Account Breakdown')).toBeVisible();
  });

  test('Dividends tab shows monthly summary when account selected', async ({ page }) => {
    await page.goto('/portfolio?tab=dividends&account=1', { waitUntil: 'domcontentloaded' });
    await expect(page.getByText('Monthly Dividend Income')).toBeVisible({ timeout: 20000 });
    // Trend chart X-axis labels are month names (no year suffix). Scope to the
    // axis tick text: on desktop the recharts tooltip label also matches 'Jan'.
    const monthTick = (name: string) =>
      page.locator('.recharts-xAxis .recharts-cartesian-axis-tick-value').filter({ hasText: name });
    await expect(monthTick('Jan')).toBeVisible();
    await expect(monthTick('Feb')).toBeVisible();
    // Summary section renders the mocked trailing 12M income value
    await expect(page.getByText('$4,520.50')).toBeVisible();
  });

  test('Transactions tab shows transactions when account selected', async ({ page }) => {
    await page.goto('/portfolio?tab=transactions&account=1', { waitUntil: 'domcontentloaded' });
    await expect(page.getByText('AAPL')).toBeVisible({ timeout: 20000 });
    await expect(page.getByText('MSFT')).toBeVisible();
  });

  test('Risk tab renders risk analytics with period presets', async ({ page }) => {
    await page.goto('/portfolio?tab=risk', { waitUntil: 'domcontentloaded' });
    await expect(page.getByText('Portfolio Risk Analytics')).toBeVisible({ timeout: 20000 });
    // TimePeriodSelector renders PERIOD_OPTIONS: 1W/1M/1Y/YTD/All Time (no 1D)
    await expect(page.getByRole('button', { name: '1W', exact: true })).toBeVisible();
    await expect(page.getByRole('button', { name: '1M', exact: true })).toBeVisible();
    await expect(page.getByRole('button', { name: '1Y', exact: true })).toBeVisible();
    await expect(page.getByRole('button', { name: 'YTD', exact: true })).toBeVisible();
    await expect(page.getByRole('button', { name: 'All Time', exact: true })).toBeVisible();
    await expect(page.getByRole('button', { name: '1D', exact: true })).toHaveCount(0);
    // Primary metric cards render from the mocked risk-metrics payload
    await expect(page.getByText('Sharpe Ratio')).toBeVisible();
  });
});