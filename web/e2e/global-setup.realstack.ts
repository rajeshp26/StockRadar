import { chromium, type Browser, type Page } from '@playwright/test';
import path from 'path';
import dotenv from 'dotenv';
import fs from 'fs';

// Real-stack verification setup: logs in against port 3001 (the fresh dev
// server) so the storage state's origin-scoped Supabase session matches the
// baseURL the specs use. No production code depends on this file.
dotenv.config({ path: path.join(__dirname, '..', '.env.e2e') });

const AUTH_DIR = path.join(__dirname, '.auth');
const AUTH_FILE = path.join(AUTH_DIR, 'user.json');
const BASE_URL = 'http://localhost:3001';

async function globalSetup() {
  const email = process.env.E2E_TEST_EMAIL;
  const password = process.env.E2E_TEST_PASSWORD;
  if (!email || !password) {
    console.warn('[REALSTACK] E2E credentials missing.');
    return;
  }

  if (!fs.existsSync(AUTH_DIR)) fs.mkdirSync(AUTH_DIR, { recursive: true });

  const browser: Browser = await chromium.launch({ headless: true });
  const page: Page = await browser.newPage({ baseURL: BASE_URL });
  try {
    await page.goto(BASE_URL + '/login', { waitUntil: 'domcontentloaded', timeout: 60000 });
    await page.waitForSelector('#email', { timeout: 15000 });
    await page.waitForSelector('#password', { timeout: 5000 });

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
        await page.waitForTimeout(2000);
      }
    }
    if (!loggedIn) throw new Error('REALSTACK login failed');

    await page.waitForTimeout(2000);
    await page.context().storageState({ path: AUTH_FILE });
    console.log('[REALSTACK] auth state saved for', page.url());
  } finally {
    await browser.close();
  }
}

export default globalSetup;
