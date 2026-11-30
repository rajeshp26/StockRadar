import { test, expect } from '@playwright/test';
import {
  assertWatchlistReachable,
  csrfHeaders,
  gotoDashboardReady,
  readFixture,
  type FixtureManifest,
} from './fixture';

/**
 * AC-5 browser evidence for the security-master architecture.
 *
 * A ticker is not an instrument. META/NMS/COMMON and META/NEO/CDR are two
 * tradable listings with different provider symbols and prices.
 *
 * The fixture manifest supplies the watchlist ID and security IDs. Nothing in
 * this spec assumes a shared database row such as "watchlist 6"; beforeEach
 * proves the manifest rows are owned by the authenticated E2E session.
 */
test.describe('Dual listing (AC-5)', () => {
  const PROXY = '/api/proxy';

  let fixture: FixtureManifest;
  let watchlistId: number;
  let watchlistName: string;
  let nmsSecurityId: number;
  let neoSecurityId: number;
  let addedItemId: number | undefined;

  test.beforeEach(async ({ page }) => {
    fixture = readFixture();
    const dual = fixture.watchlists.dual_listing;
    watchlistId = dual.id;
    watchlistName = dual.name;
    nmsSecurityId = dual.nms_security_id;
    neoSecurityId = dual.neo_security_id;
    addedItemId = undefined;

    // Fail closed if the fixture watchlist is not owned by this session or is
    // missing the NMS baseline. The NEO row is created by the test itself.
    const structure = await assertWatchlistReachable(page, dual, nmsSecurityId);

    // Start clean: remove any META/NEO row left by a previous aborted run.
    const metaNeo = structure.stocks.find(
      (stock) => Number(stock.securityId) === neoSecurityId,
    );
    if (metaNeo?.id) {
      await page.request.post(`${PROXY}/watchlist-items/delete`, {
        headers: await csrfHeaders(page),
        data: { item_id: metaNeo.id },
      });
    }
  });

  test.afterEach(async ({ page }) => {
    if (addedItemId) {
      await page.request
        .post(`${PROXY}/watchlist-items/delete`, {
          headers: await csrfHeaders(page),
          data: { item_id: addedItemId },
        })
        .catch(() => undefined);
    }
  });

  // Proves: search badges -> add -> distinct prices -> reload -> real SSE frame.
  test('badges, prices, reload, SSE', async ({ page }, testInfo) => {
    const sseUrls: string[] = [];
    page.on('request', (req) => {
      if (req.url().includes('/watchlists/stream')) sseUrls.push(req.url());
    });

    // Observe the real EventSource frames without replacing the transport. This is a
    // passive tap: the app still opens its own authenticated connection and every
    // frame comes from the running backend's /watchlists/stream endpoint.
    await page.addInitScript(() => {
      (window as Window & { __sseFrames?: unknown[] }).__sseFrames = [];
      const NativeEventSource = window.EventSource;
      (window as Window & { EventSource: typeof EventSource }).EventSource = class extends NativeEventSource {
        constructor(url: string | URL, init?: EventSourceInit) {
          super(url, init);
          this.addEventListener('message', (event: MessageEvent) => {
            try {
              (window as Window & { __sseFrames?: unknown[] }).__sseFrames?.push(
                JSON.parse(event.data),
              );
            } catch {
              // keep-alive frames are not JSON; ignore them
            }
          });
        }
      };
    });

    const selectWatchlist = async () => {
      await page.locator('button[aria-haspopup="listbox"]').click();
      await page.locator('[role="option"]', { hasText: watchlistName }).click();
      await expect(page.getByRole('button', { name: 'Add Stock' })).toBeVisible({ timeout: 15000 });
    };

    await gotoDashboardReady(page);
    await expect(page.locator('button[aria-haspopup="listbox"]')).toBeVisible({ timeout: 20000 });
    await selectWatchlist();

    const nmsBadge = page.locator(
      `[data-testid="listing-exchange-badge"][data-security-id="${nmsSecurityId}"]`,
    );
    const neoBadge = page.locator(
      `[data-testid="listing-exchange-badge"][data-security-id="${neoSecurityId}"]`,
    );

    // META/NMS comes from the fixture; META/NEO is the item under test.
    await expect(nmsBadge).toBeVisible({ timeout: 15000 });
    await expect(neoBadge).toHaveCount(0);

    // --- 1. Typeahead shows both listings with a real exchange identity control --
    await page.getByRole('button', { name: 'Add Stock' }).click();
    const dialog = page.locator('[role="dialog"]');
    await expect(dialog).toBeVisible();
    await dialog.locator('#dialog-symbol').fill('META');

    const suggestions = dialog.locator('[data-testid="listing-suggestion"]');
    await expect(suggestions.first()).toBeVisible({ timeout: 20000 });
    const nms = dialog.locator('[data-testid="listing-suggestion"][data-symbol="META"][data-exchange="NMS"]');
    const neo = dialog.locator('[data-testid="listing-suggestion"][data-symbol="META"][data-exchange="NEO"][data-kind="CDR"]');
    await expect(nms).toHaveCount(1);
    await expect(neo).toHaveCount(1);
    await expect(nms).toContainText('META');
    await expect(neo).toContainText('META');

    // --- 2. Add the alternate listing (same ticker, different instrument) --------
    await neo.click();
    await expect(dialog.getByText('CDR', { exact: true })).toBeVisible();
    await dialog.getByRole('button', { name: /Add to Watchlist/ }).click();
    await expect(dialog).toBeHidden({ timeout: 20000 });

    // Resolve the created item id from the API response for teardown.
    const afterAdd = await page.request.post(`${PROXY}/watchlists/${watchlistId}/structure`, {
      headers: await csrfHeaders(page),
    });
    addedItemId = (await afterAdd.json()).stocks?.find(
      (s: { securityId?: number }) => Number(s.securityId) === neoSecurityId,
    )?.id;

    // --- 3. Both listings render with distinct exchange badges and prices -------
    await expect(neoBadge).toBeVisible({ timeout: 15000 });
    await expect(nmsBadge).toContainText('NMS');
    await expect(neoBadge).toContainText('NEO');
    await expect(neoBadge).toContainText('CDR');

    const readPrices = async (): Promise<{ nms: number; neo: number }> => {
      const card = async (badge: typeof nmsBadge): Promise<number> => {
        const text = await badge
          .locator('xpath=ancestor::*[contains(@class,"glass-panel") or contains(@class,"group")][1]')
          .innerText();
        const match = text.match(/\$\s?([\d,]+\.\d{2})/);
        if (!match) throw new Error(`no price in card: ${text.slice(0, 200)}`);
        return Number(match[1].replace(/,/g, ''));
      };
      return { nms: await card(nmsBadge), neo: await card(neoBadge) };
    };

    const before = await readPrices();
    expect(Number.isFinite(before.nms)).toBeTruthy();
    expect(Number.isFinite(before.neo)).toBeTruthy();
    // The original defect was two META rows sharing one price. They must differ.
    expect(before.nms).not.toEqual(before.neo);
    await page.screenshot({
      path: testInfo.outputPath('listing-identity-after-add.png'),
      fullPage: true,
    });

    // --- 3b. A real listing-scoped SSE price_update arrives from the backend ----
    // SSE transport identity is not viewport-specific. Asserting it in every
    // project would consume the proxy's 3-connections/minute SSE budget four
    // times in one run and fail the last project for rate limiting, not for a
    // defect. The frame contract is proven once; both viewports still prove
    // the badges, prices, add flow, and reload persistence.
    if (testInfo.project.name === 'chromium') {
      await expect.poll(async () => page.evaluate(
        (id) => ((window as Window & { __sseFrames?: Array<Record<string, unknown>> }).__sseFrames ?? [])
          .filter((frame) => frame.type === 'price_update' && frame.security_id === id)
          .length,
        neoSecurityId,
      )).toBeGreaterThan(0);
      const cdrFrames = await page.evaluate(
        (id) => ((window as Window & { __sseFrames?: Array<Record<string, unknown>> }).__sseFrames ?? [])
          .filter((frame) => frame.type === 'price_update' && frame.security_id === id),
        neoSecurityId,
      );
      const cdrFrame = cdrFrames[cdrFrames.length - 1];
      expect(cdrFrame.exchange).toBe('NEO');
      expect(cdrFrame.kind).toBe('CDR');
      expect(cdrFrame.provider_symbol).toBe('META.NE');
      expect(Number(cdrFrame.price)).toBeCloseTo(before.neo, 2);
    }

    // --- 4. Reload: identity and independent prices persist from the catalog ----
    await gotoDashboardReady(page);
    await selectWatchlist();
    await expect(nmsBadge).toBeVisible({ timeout: 15000 });
    await expect(neoBadge).toBeVisible({ timeout: 15000 });
    const after = await readPrices();
    expect(after.nms).toEqual(before.nms);
    expect(after.neo).toEqual(before.neo);
    expect(after.nms).not.toEqual(after.neo);
    await page.screenshot({
      path: testInfo.outputPath('listing-identity-after-reload.png'),
      fullPage: true,
    });

    // --- 5. Listing-scoped SSE stream is connected ------------------------------
    expect(sseUrls.length).toBeGreaterThan(0);
  });
});
