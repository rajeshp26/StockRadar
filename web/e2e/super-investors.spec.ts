import { test, expect, type Page, type Response } from '@playwright/test';

/* ============================================================================
 * Super Investors Tab — End-to-End Tests
 * ============================================================================
 *
 * Covers the performance + reliability fix for the Super Investors tab
 * (analysis page):
 *   - Tab data loads fast through the Next.js proxy (no SEC fetch on request)
 *   - Backend serves from the DB read model (view) + TTL cache
 *   - Cache-Control header is forwarded by the proxy for non-mutating reads
 *   - A ticker with no tracked holdings degrades gracefully (empty state, no
 *     crash, no long hang) and queues a background refresh
 *
 * Prerequisites:
 *   - Frontend running at localhost:3000
 *   - Backend running at localhost:8001 (WSL) with the Super Investors fix
 *   - Auth state saved in e2e/.auth/user.json
 * ========================================================================== */

const MSFT = 'MSFT';
const UNKNOWN_TICKER = 'ZZZZZYQ';

/** Measure the super-investors API call through the proxy triggered by opening the analysis page. */
async function openTabAndCaptureResponse(
  page: Page,
  symbol: string,
): Promise<{ response: Response; elapsedMs: number }> {
  const resPromise = page.waitForResponse(
    (r) =>
      r.url().includes(`/api/proxy/analysis/${symbol}/super-investors`) &&
      r.request().method() === 'GET',
    { timeout: 15000 },
  );

  const started = Date.now();
  await page.goto(`/analysis/${symbol}`);

  const tab = page.locator('.glass-segmented button', { hasText: 'Super Investors' });
  await expect(tab).toBeVisible({ timeout: 15000 });

  // The tab mounts lazily and its query fires on activation. The click can be
  // swallowed by a re-render, so retry until the response arrives.
  await expect(async () => {
    await tab.click();
    await resPromise;
  }).toPass({ timeout: 20000 });

  const response = await resPromise;
  return { response, elapsedMs: Date.now() - started };
}

test.describe('Super Investors Tab — Fast Reliable Load', () => {
  test('SI-01: Tab data loads fast through the proxy', async ({ page }) => {
    const { response, elapsedMs } = await openTabAndCaptureResponse(page, MSFT);

    // The old behaviour (synchronous SEC fetch) took 5.2s+ per request and
    // often exceeded the client timeout; the fix serves from the DB view +
    // cache in milliseconds. A hard ceiling of 3s cleanly separates them.
    expect(elapsedMs, `super-investors response took ${elapsedMs}ms`).toBeLessThan(3000);

    expect(response.status()).toBe(200);
    const body = (await response.json()) as {
      source: string;
      as_of: string | null;
      holders: unknown[];
      overlap_count: number;
    };
    expect(body.source).toBe('database');
    expect(body.as_of).toBeTruthy();
    expect(body.holders.length).toBeGreaterThan(0);
    expect(body.overlap_count).toBeGreaterThan(0);
  });

  test('SI-02: Tab renders holder data from the database read model', async ({ page }) => {
    const { response } = await openTabAndCaptureResponse(page, MSFT);
    expect(response.status()).toBe(200);

    // 13F quarter the backend serves must be visible in the UI
    await expect(page.locator('p', { hasText: 'Terry Smith' }).first()).toBeVisible({ timeout: 10000 });
    await expect(page.locator('text=Fundsmith LLP').first()).toBeVisible({ timeout: 5000 });
    await expect(page.locator('text=Current Holders')).toBeVisible({ timeout: 5000 });
  });

  test('SI-03: Proxy forwards Cache-Control from the backend', async ({ page }) => {
    const { response } = await openTabAndCaptureResponse(page, MSFT);

    expect(response.status()).toBe(200);
    const cacheControl = response.headers()['cache-control'] || '';
    expect(cacheControl).toContain('public');
    expect(cacheControl).toContain('max-age=900');
  });

  test('SI-04: Ticker with no tracked holdings degrades gracefully (no crash, no hang)', async ({ page }) => {
    const errors: string[] = [];
    page.on('pageerror', (err) => errors.push(err.message));

    const { response, elapsedMs } = await openTabAndCaptureResponse(page, UNKNOWN_TICKER);

    // Never hangs: the endpoint responds immediately with an empty payload
    // and queues a background investor refresh instead of fetching SEC live.
    expect(elapsedMs, `miss-path response took ${elapsedMs}ms`).toBeLessThan(3000);
    expect(response.status()).toBe(200);

    const body = (await response.json()) as {
      source: string;
      holders: unknown[];
      overlap_count: number;
    };
    expect(body.source).toBe('database');
    expect(body.holders).toHaveLength(0);
    expect(body.overlap_count).toBe(0);

    // UI shows the documented empty state, no error boundary, no page errors
    await expect(
      page.locator('text=is not currently held by any tracked super investors'),
    ).toBeVisible({ timeout: 10000 });
    expect(errors).toHaveLength(0);
  });

  test('SI-05: Repeat load on a pre-warmed backend is instant', async ({ page }) => {
    // Warm the server-side TTL cache on a dedicated page. Reusing one page for
    // two navigations to the same URL can leave a stale/blank render state and
    // measures client routing rather than a repeat server load.
    const warmPage = await page.context().newPage();
    try {
      await openTabAndCaptureResponse(warmPage, MSFT);
    } finally {
      await warmPage.close();
    }

    // Second activation hits the TTL cache: well under 2.5s
    const measurePage = await page.context().newPage();
    try {
      const { response, elapsedMs } = await openTabAndCaptureResponse(measurePage, MSFT);
      expect(response.status()).toBe(200);
      expect(elapsedMs, `warm-cache response took ${elapsedMs}ms`).toBeLessThan(2500);
    } finally {
      await measurePage.close();
    }
  });
});