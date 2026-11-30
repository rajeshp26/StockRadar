import { expect, test, type Page } from '@playwright/test';

async function mockPortfolioApis(page: Page) {
  await page.route('**/api/proxy/portfolio/accounts', (route) =>
    route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({ accounts: [] }),
    })
  );

  await page.route('**/api/proxy/portfolio/dashboard', (route) =>
    route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({ accounts: [], overview: null }),
    })
  );

  await page.route('**/api/proxy/portfolio/overview*', (route) =>
    route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({
        success: true,
        net_worth: 0,
        total_cost_basis: 0,
        total_gain_loss: 0,
        total_gain_loss_pct: 0,
        ytd_dividends: 0,
        total_holdings_count: 0,
        accounts_count: 0,
        top_holdings: [],
        account_breakdown: [],
        value_currency: 'CAD',
      }),
    })
  );

  await page.route('**/api/proxy/portfolio/brokerages', (route) =>
    route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({
        brokerages: [{
          brokerage_id: 1,
          brokerage_code: 'wealthsimple',
          brokerage_name: 'Wealthsimple',
          country_code: 'CA',
        }],
      }),
    })
  );

  await page.route('**/api/proxy/portfolio/import', (route) => {
    expect(route.request().method()).toBe('POST');
    return route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({
        success: true,
        import_batch_id: 'resume-batch',
        status: 'pending',
        total_rows: 2,
        duplicate_import: true,
        previous_import_date: '2026-01-01T00:00:00Z',
        previous_import_id: 9,
        warning: 'This CSV has already been imported; only new rows will be added.',
      }),
    });
  });

  await page.route('**/api/proxy/portfolio/import/*/status', (route) =>
    route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({
        success: true,
        import_batch_id: 'resume-batch',
        status: 'completed',
        total_rows: 2,
        rows_parsed: 2,
        rows_inserted: 0,
        result: {
          success: true,
          transactions_imported: 0,
          transactions_duplicate: 2,
        },
      }),
    })
  );
}

test('a repeat CSV upload warns but remains importable so the import can resume', async ({ page }) => {
  await mockPortfolioApis(page);

  await page.goto('/portfolio', { waitUntil: 'domcontentloaded' });
  await page.getByRole('button', { name: /Import CSV/i }).click();

  await page.locator('#brokerage').click();
  await page.getByRole('option', { name: /Wealthsimple/i }).click();

  await page.locator('#csv-file').setInputFiles({
    name: 'activities-export.csv',
    mimeType: 'text/csv',
    buffer: Buffer.from('effective_date,account_id\n2026-01-07,HQ035ZHK5CAD\n'),
  });

  const importButton = page.getByRole('button', { name: 'Import', exact: true });
  await expect(importButton).toBeEnabled();
  await importButton.click();

  await expect(page.getByText('Duplicate Import Detected')).toBeVisible();
  await expect(page.getByText(/only new rows will be added/)).toBeVisible();
  await expect(importButton).toBeEnabled();
});

test('a rejected queue request shows the backend error instead of a generic failure', async ({ page }) => {
  await mockPortfolioApis(page);

  await page.route('**/api/proxy/portfolio/import', (route) =>
    route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({
        success: false,
        error: 'Unsupported brokerage: WS_TRADE',
      }),
    })
  );

  await page.goto('/portfolio', { waitUntil: 'domcontentloaded' });
  await page.getByRole('button', { name: /Import CSV/i }).click();

  await page.locator('#brokerage').click();
  await page.getByRole('option', { name: /Wealthsimple/i }).click();

  await page.locator('#csv-file').setInputFiles({
    name: 'activities-export.csv',
    mimeType: 'text/csv',
    buffer: Buffer.from('effective_date,account_id\n2026-01-07,HQ035ZHK5CAD\n'),
  });

  await page.getByRole('button', { name: 'Import', exact: true }).click();

  await expect(page.getByText('Unsupported brokerage: WS_TRADE')).toBeVisible();
  await expect(page.getByText('An error occurred during import')).toHaveCount(0);
});
