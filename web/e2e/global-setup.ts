import { chromium, type Browser, type Page } from '@playwright/test';
import path from 'path';
import dotenv from 'dotenv';
import fs from 'fs';

// env file lives at web/.env.e2e (repo-root convention for the web package)
dotenv.config({ path: path.join(__dirname, '..', '.env.e2e') });

const AUTH_DIR = path.join(__dirname, '.auth');
const AUTH_FILE = path.join(AUTH_DIR, 'user.json');
const FIXTURE_FILE = path.join(AUTH_DIR, 'fixture.json');
const RUN_ID_RE = /^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$/;
// The full suite keeps the 90-minute bound. A scoped run (a few specs) may
// declare its own upper bound so the session-lifetime precondition matches the
// work it guards; the local Supabase JWT TTL is 3600s
// (backend/supabase/config.toml:168), so the 90-minute default requires a
// provider that issues >=105 minutes.
const DEFAULT_EXPECTED_RUN_MS = 90 * 60 * 1000;
const configuredRunMs = Number(process.env.E2E_EXPECTED_RUN_MS);
const EXPECTED_RUN_MS =
  Number.isFinite(configuredRunMs) && configuredRunMs > 0
    ? configuredRunMs
    : DEFAULT_EXPECTED_RUN_MS;
const TTL_MARGIN_MS = 15 * 60 * 1000;

function requireRunId(): string {
  const runId = process.env.E2E_RUN_ID;
  if (!runId || !RUN_ID_RE.test(runId)) {
    throw new Error(
      '[E2E] BLOCKED: E2E_RUN_ID must be set and match [A-Za-z0-9][A-Za-z0-9._-]{0,63}',
    );
  }
  return runId;
}

function assertFixtureRun(runId: string): void {
  if (!fs.existsSync(FIXTURE_FILE)) {
    throw new Error(
      `[E2E] BLOCKED: fixture manifest not found at ${FIXTURE_FILE}. ` +
      'Run: python3 verification_output/e2e_fixture_bootstrap.py',
    );
  }
  const fixture = JSON.parse(fs.readFileSync(FIXTURE_FILE, 'utf8')) as { run_id?: string };
  if (fixture.run_id !== runId) {
    throw new Error(
      `[E2E] BLOCKED: fixture run_id=${fixture.run_id ?? 'missing'} does not match E2E_RUN_ID=${runId}`,
    );
  }
}

function jwtExpiry(cookieValue: string): number | undefined {
  const payload = cookieValue.split('.')[1];
  if (!payload) return undefined;
  try {
    const decoded = JSON.parse(Buffer.from(payload, 'base64url').toString('utf8')) as {
      exp?: number;
    };
    return typeof decoded.exp === 'number' ? decoded.exp : undefined;
  } catch {
    return undefined;
  }
}

async function globalSetup() {
  const email = process.env.E2E_TEST_EMAIL;
  const password = process.env.E2E_TEST_PASSWORD;
  const baseURL = process.env.E2E_BASE_URL || 'http://localhost:3000';

  // Hard precondition: missing credentials make the run UNVERIFIABLE, not green.
  // A skip in a spec still counts as a skip in the G6 summary.
  if (!email || !password) {
    throw new Error('[E2E] BLOCKED: E2E_TEST_EMAIL and E2E_TEST_PASSWORD must be injected');
  }

  const runId = requireRunId();
  assertFixtureRun(runId);

  if (!fs.existsSync(AUTH_DIR)) {
    fs.mkdirSync(AUTH_DIR, { recursive: true });
  }

  const browser: Browser = await chromium.launch({ headless: true });
  const page: Page = await browser.newPage({ baseURL });

  try {
    console.log(`[E2E] Navigating to login page at ${baseURL}/login`);
    await page.goto(baseURL + '/login', { waitUntil: 'domcontentloaded', timeout: 60000 });

    // Wait for the login form to be rendered (SSR HTML)
    await page.waitForSelector('#email', { timeout: 15000 });
    await page.waitForSelector('#password', { timeout: 5000 });
    console.log('[E2E] Login form found');

    // The form is server-rendered; React attaches the submit handler only after
    // the client bundle hydrates. Clicking a non-hydrated form is a silent
    // no-op (no request, no navigation), so fill + submit with a retry loop
    // until navigation actually occurs. Re-filling after hydration also fixes
    // the case where a pre-hydration fill gets reset by React on mount.
    let loggedIn = false;
    for (let attempt = 1; attempt <= 3; attempt++) {
      await page.fill('#email', email);
      await page.fill('#password', password);
      await page.click('button[type="submit"]');
      try {
        await page.waitForURL((url) => !url.pathname.includes('/login'), {
          timeout: attempt === 1 ? 15000 : 20000,
        });
        loggedIn = true;
        break;
      } catch {
        console.log(
          `[E2E] Login attempt ${attempt} did not navigate (hydration race?), retrying...`
        );
        await page.waitForTimeout(2000);
      }
    }
    if (!loggedIn) {
      throw new Error('Login failed after 3 attempts — never navigated away from /login');
    }

    const finalUrl = page.url();
    // Wait a moment for the Supabase session (localStorage) and the __session
    // cookie (set via POST /api/auth/session) to persist
    await page.waitForTimeout(2000);

    const cookies = await page.context().cookies();
    const sessionCookie = cookies.find((cookie) => cookie.name === '__session');
    const exp = sessionCookie ? jwtExpiry(sessionCookie.value) : undefined;
    if (!exp) {
      throw new Error('[E2E] BLOCKED: authenticated session cookie has no readable exp');
    }
    const minimumExp = Math.floor((Date.now() + EXPECTED_RUN_MS + TTL_MARGIN_MS) / 1000);
    if (exp < minimumExp) {
      throw new Error(
        `[E2E] BLOCKED: session exp=${exp} is before required minimum ${minimumExp}`,
      );
    }

    const protectedResponse = await page.request.get(`${baseURL}/api/proxy/portfolio/brokerages`);
    if (!protectedResponse.ok()) {
      const body = (await protectedResponse.text()).slice(0, 300);
      throw new Error(
        `[E2E] BLOCKED: protected endpoint returned HTTP ${protectedResponse.status()}: ${body}`,
      );
    }

    console.log(`[E2E] Navigation complete — current URL: ${finalUrl}`);

    // Save storage state (Supabase GoTrue session + __session cookie)
    await page.context().storageState({ path: AUTH_FILE });
    console.log('[E2E] Global setup complete — auth state saved.');
  } catch (error) {
    console.error('[E2E] Global setup failed.');
    try {
      await page.screenshot({ path: path.join(AUTH_DIR, 'setup-failure.png'), timeout: 5000 });
    } catch { /* ignore screenshot errors */ }
    console.log(`[E2E] URL at failure: ${page.url()}`);
    throw error;
  } finally {
    await browser.close();
  }
}

export default globalSetup;
