import { expect, test } from '@playwright/test';

/**
 * Real-stack proof for the CSV import UI. No page.route() mocks, no fixtures:
 * - brokerages come from the live /portfolio/brokerages endpoint
 * - the file is the actual Wealthsimple export that failed for the user
 * - the import and status polling run against the live backend and Supabase
 *
 * Intentional no-op re-upload: the real CSV was imported in an earlier session,
 * so this asserts the exact "nothing new" messaging the user asked for.
 */
const REAL_CSV = 'C:/Users/rajes/Downloads/activities-export-2026-10-07.csv';

async function openImportModal(page: import('@playwright/test').Page) {
  await page.goto('/portfolio', { waitUntil: 'domcontentloaded' });
  await page.getByRole('button', { name: /Import CSV/i }).click();
}

test('real stack: re-upload via the legacy WS_TRADE option reports no-op with counts', async ({ page }) => {
  page.on('response', async (res) => {
    if (/\/api\/proxy\/portfolio\/import/.test(res.url())) {
      const body = await res.text().catch(() => '<unreadable>');
      console.log('REAL IMPORT HTTP', res.request().method(), res.status(), body.slice(0, 800));
    }
  });
  page.on('console', (msg) => {
    if (msg.type() === 'error') console.log('REAL BROWSER ERROR', msg.text());
  });

  // Prove the option exists in the real data before selecting it. This is the
  // exact input that the mocked spec never exercised.
  const response = await page.request.get('/api/proxy/portfolio/brokerages');
  expect(response.ok(), `brokerages status ${response.status()}`).toBeTruthy();
  const payload = await response.json();
  const brokerages = payload.brokerages ?? payload;
  const legacy = brokerages.find((b: { brokerage_code: string }) => b.brokerage_code === 'WS_TRADE');
  expect(legacy, 'live brokerage list must contain legacy WS_TRADE').toBeTruthy();
  console.log('REAL brokerage option:', legacy.brokerage_code, '/', legacy.brokerage_name);

  await openImportModal(page);
  await page.locator('#brokerage').click();
  await page.getByRole('option', { name: new RegExp(legacy.brokerage_name) }).click();
  await page.locator('#csv-file').setInputFiles(REAL_CSV);

  const importButton = page.getByRole('button', { name: 'Import', exact: true });
  await expect(importButton).toBeEnabled();
  await importButton.click();

  // Queue must succeed with the legacy code, not return a hidden success:false.
  await expect(page.getByText('Import Failed')).toHaveCount(0);

  // Status polling completes. On an exact re-upload the UI must say "nothing
  // new", not "Import Successful / 0 transactions imported".
  await expect(page.getByText('Nothing New to Import')).toBeVisible({ timeout: 120_000 });
  await expect(page.getByText(/rows already imported — skipped/)).toBeVisible();
  await expect(page.getByText('Your portfolio is already up to date. No changes were made.')).toBeVisible();
  await expect(page.getByText('Already Up to Date', { exact: true })).toBeVisible();
  await expect(page.getByText('All 2,463 rows were already imported — no new transactions were added.', { exact: true })).toBeVisible();
  await expect(page.getByText('Import Successful')).toHaveCount(0);

  console.log('REAL no-op summary:', await page.locator('body').innerText().then(t =>
    t.split('\n').filter(l => /imported|skipped|up to date|Already Up to Date/i.test(l)).slice(0, 8)
  ));
});

test('real stack: a malformed CSV shows the backend reason, not a generic failure', async ({ page }) => {
  await openImportModal(page);
  await page.locator('#brokerage').click();
  await page.getByRole('option', { name: /wealthsimple/i }).first().click();

  await page.locator('#csv-file').setInputFiles({
    name: 'missing-columns.csv',
    mimeType: 'text/csv',
    buffer: Buffer.from('date,symbol,amount\n2026-01-07,AAPL,10\n'),
  });
  await page.getByRole('button', { name: 'Import', exact: true }).click();

  await expect(page.getByText('Import Failed')).toBeVisible({ timeout: 30_000 });
  await expect(page.getByText(/^Reason: /)).toContainText(/Missing required columns|required columns/i);
  await expect(page.getByText('An error occurred during import')).toHaveCount(0);
});
