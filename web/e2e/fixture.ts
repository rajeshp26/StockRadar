import fs from 'fs';
import path from 'path';
import { expect, type Page } from '@playwright/test';

/**
 * Fixture contract for authenticated browser tests.
 *
 * The manifest is produced by verification_output/e2e_fixture_bootstrap.py. It
 * contains watchlist IDs and catalog security IDs only — never credentials,
 * auth IDs, user IDs, or tokens. Specs read IDs from this manifest instead of
 * hardcoding database rows, so a different test profile cannot break them.
 */
export interface WatchlistFixture {
  id: number;
  name: string;
  item_count: number;
  nms_security_id?: number;
  neo_security_id?: number;
}

export interface FixtureManifest {
  version: number;
  run_id: string;
  generated_at: string;
  watchlists: {
    default: WatchlistFixture;
    dual_listing: WatchlistFixture & {
      nms_security_id: number;
      neo_security_id: number;
    };
  };
}

const MANIFEST_PATH = path.join(__dirname, '.auth', 'fixture.json');
const RUN_ID_RE = /^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$/;

function isObject(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value);
}

function readWatchlist(value: unknown, label: string): WatchlistFixture {
  if (!isObject(value)) {
    throw new Error(`[E2E fixture] Missing watchlist block: ${label}`);
  }
  const { id, name, item_count } = value;
  if (!Number.isInteger(id) || typeof name !== 'string' || !Number.isInteger(item_count)) {
    throw new Error(`[E2E fixture] Invalid watchlist block: ${label}`);
  }
  return { id: id as number, name, item_count: item_count as number };
}

/** Fail closed: no manifest, stale manifest, or malformed manifest stops the run. */
export function readFixture(): FixtureManifest {
  if (!fs.existsSync(MANIFEST_PATH)) {
    throw new Error(
      `[E2E fixture] Manifest not found at ${MANIFEST_PATH}. ` +
      'Run: python3 verification_output/e2e_fixture_bootstrap.py',
    );
  }

  let parsed: unknown;
  try {
    parsed = JSON.parse(fs.readFileSync(MANIFEST_PATH, 'utf8'));
  } catch (error) {
    throw new Error(`[E2E fixture] Manifest is not valid JSON: ${String(error)}`);
  }

  if (!isObject(parsed) || parsed.version !== 1 || typeof parsed.generated_at !== 'string') {
    throw new Error('[E2E fixture] Unsupported manifest version or missing generated_at');
  }

  // Run identity replaces the old 24-hour TTL. A manifest is valid only for the
  // run that created it; age alone never proves the rows still belong to us.
  const expectedRunId = process.env.E2E_RUN_ID;
  if (!expectedRunId || !RUN_ID_RE.test(expectedRunId)) {
    throw new Error(
      '[E2E fixture] E2E_RUN_ID must be set and match [A-Za-z0-9][A-Za-z0-9._-]{0,63}',
    );
  }
  if (typeof parsed.run_id !== 'string' || !RUN_ID_RE.test(parsed.run_id)) {
    throw new Error('[E2E fixture] Manifest is missing a valid run_id');
  }
  if (parsed.run_id !== expectedRunId) {
    throw new Error(
      `[E2E fixture] Manifest run_id=${parsed.run_id} does not match E2E_RUN_ID=${expectedRunId}. ` +
      'Run: python3 verification_output/e2e_fixture_bootstrap.py',
    );
  }

  if (!isObject(parsed.watchlists)) {
    throw new Error('[E2E fixture] Missing watchlists block');
  }

  const rawDual = parsed.watchlists.dual_listing;
  const defaultWatchlist = readWatchlist(parsed.watchlists.default, 'default');
  const dualListing = readWatchlist(rawDual, 'dual_listing');
  if (!isObject(rawDual)) {
    throw new Error('[E2E fixture] Invalid dual_listing block');
  }
  const nmsSecurityId = rawDual.nms_security_id;
  const neoSecurityId = rawDual.neo_security_id;
  if (!Number.isInteger(nmsSecurityId) || !Number.isInteger(neoSecurityId)) {
    throw new Error('[E2E fixture] dual_listing security IDs are missing');
  }

  if (defaultWatchlist.item_count < 1 || dualListing.item_count < 1) {
    throw new Error('[E2E fixture] Fixture watchlists must contain at least one stock');
  }

  return {
    version: 1,
    run_id: parsed.run_id,
    generated_at: parsed.generated_at,
    watchlists: {
      default: defaultWatchlist,
      dual_listing: {
        ...dualListing,
        nms_security_id: nmsSecurityId as number,
        neo_security_id: neoSecurityId as number,
      },
    },
  };
}

interface StructureStock {
  id?: number;
  securityId?: number;
}

export interface WatchlistStructure {
  stocks: StructureStock[];
}

/** Prove the dashboard is showing the exact watchlist named in the manifest. */
export async function assertActiveWatchlist(
  page: Page,
  watchlist: WatchlistFixture,
): Promise<void> {
  const switcher = page.locator('button[aria-haspopup="listbox"]');
  await expect(switcher).toBeVisible();
  await expect(switcher).toContainText(watchlist.name);
}

/**
 * Navigate to the dashboard until the authenticated watchlist UI is actually
 * ready. The proxy's write tier allows 10 mutations per 10s, so back-to-back
 * specs can transiently render the error state. Bounded backoff absorbs that
 * window; a persistent error still fails loudly.
 */
export async function gotoDashboardReady(page: Page): Promise<void> {
  const delays = [0, 4000, 8000, 12000];
  for (const delay of delays) {
    if (delay > 0) await page.waitForTimeout(delay);
    await page.goto('/dashboard', { waitUntil: 'domcontentloaded' });
    try {
      // A single navigation needs time to hydrate the auth provider and render
      // the switcher; checking too early just restarts the loop and never lets
      // the page settle.
      await expect(page.locator('button[aria-haspopup="listbox"]')).toBeVisible({
        timeout: 8000,
      });
      return;
    } catch {
      // Transient 429 or hydration race — back off and try a fresh navigation.
    }
  }
  const errorState = await page.getByRole('heading', { name: 'Failed to load watchlist' }).count();
  throw new Error(
    `[E2E fixture] dashboard never became ready${errorState ? '; last state: Failed to load watchlist' : ''}`,
  );
}

/** Build the proxy's HMAC double-submit CSRF headers from the browser cookie jar. */
export async function csrfHeaders(page: Page): Promise<Record<string, string>> {
  const cookies = await page.context().cookies();
  const token = cookies.find((cookie) => cookie.name === '__csrf')?.value;
  if (!token) {
    throw new Error(
      '[E2E fixture] __csrf cookie is missing; the authenticated session was not established',
    );
  }
  return {
    'X-Requested-With': 'XMLHttpRequest',
    'X-CSRF-Token': token,
  };
}

/**
 * Prove the fixture watchlist belongs to the currently authenticated session
 * and contains the expected baseline listing. Uses the browser context's
 * cookies, so this is a real ownership check, not a database backdoor.
 */
export async function assertWatchlistReachable(
  page: Page,
  watchlist: WatchlistFixture,
  requiredSecurityId?: number,
): Promise<WatchlistStructure> {
  let body: { stocks?: StructureStock[] } | undefined;
  let lastStatus = 0;
  let lastDetail = '';

  // The structure endpoint is a POST, so it shares the proxy's write-rate-limit
  // bucket. Retry only 429; any 401/403/404/500 is a real failure and fails fast.
  for (const delay of [0, 4000, 8000, 12000]) {
    if (delay > 0) await page.waitForTimeout(delay);
    const response = await page.request.post(
      `/api/proxy/watchlists/${watchlist.id}/structure`,
      { headers: await csrfHeaders(page) },
    );
    if (response.ok()) {
      body = (await response.json()) as { stocks?: StructureStock[] };
      break;
    }
    lastStatus = response.status();
    lastDetail = (await response.text()).slice(0, 300);
    if (lastStatus !== 429) break;
  }

  if (!body) {
    throw new Error(
      `[E2E fixture] watchlist "${watchlist.name}" (${watchlist.id}) is not reachable: ` +
      `HTTP ${lastStatus} ${lastDetail}`,
    );
  }
  const stocks = Array.isArray(body.stocks) ? body.stocks : [];

  if (requiredSecurityId !== undefined) {
    const securityIds = new Set(
      stocks
        .map((stock) => Number(stock.securityId))
        .filter((id) => Number.isFinite(id)),
    );
    expect(
      securityIds.has(requiredSecurityId),
      `[E2E fixture] watchlist "${watchlist.name}" is missing security ${requiredSecurityId}`,
    ).toBeTruthy();
  }

  return { stocks };
}
