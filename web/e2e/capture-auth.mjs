// Capture an authenticated browser session for Playwright e2e.
//
// Opens a VISIBLE Chromium window at the app's login page, waits for a human
// to sign in, then persists the Supabase GoTrue session (localStorage tokens +
// cookies) to e2e/.auth/user.json — the storageState the Playwright config
// consumes. Replaces the need for credentials in .env.e2e.
//
// Usage: node e2e/capture-auth.mjs   (from web/)
import { chromium } from 'playwright';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const root = path.join(path.dirname(fileURLToPath(import.meta.url)), '..');
const authDir = path.join(root, 'e2e', '.auth');
const authFile = path.join(authDir, 'user.json');
const loginUrl = process.env.E2E_BASE_URL || 'http://localhost:3000/login';

const browser = await chromium.launch({ headless: false });
const context = await browser.newContext();
const page = await context.newPage();

await page.goto(loginUrl, { waitUntil: 'domcontentloaded' });
console.log(`[capture-auth] Browser opened. Please log in at ${loginUrl}`);
console.log('[capture-auth] Waiting for login to complete (5 min timeout)...');

const deadline = Date.now() + 5 * 60 * 1000;
let loggedIn = false;
while (Date.now() < deadline) {
    const pathname = await page.evaluate(() => window.location.pathname).catch(() => '');
    if (pathname && !pathname.includes('/login')) {
        loggedIn = true;
        break;
    }
    await page.waitForTimeout(1000);
}

if (!loggedIn) {
    console.error('[capture-auth] Timed out waiting for login.');
    await browser.close();
    process.exit(1);
}

// Let the Supabase session and __session cookie settle before snapshotting
await page.waitForTimeout(3000);
await context.storageState({ path: authFile });
console.log(`[capture-auth] Logged in at ${page.url()}`);
console.log(`[capture-auth] Auth state saved to ${authFile}`);
await browser.close();