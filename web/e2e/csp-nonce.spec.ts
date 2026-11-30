import { test, expect } from '@playwright/test';

/**
 * WEB-011: the production CSP must carry a fresh nonce that Next.js applies to
 * its inline bootstrap scripts. If it does not, the page renders as static HTML
 * but never hydrates — exactly the failure this spec guards against.
 */
test.use({ storageState: { cookies: [], origins: [] } });

test('production CSP nonce allows Next.js hydration', async ({ page }) => {
  // A dev-compiled artifact cannot prove the production CSP contract. Keep this
  // as a BLOCKED precondition so an absent build is never mistaken for a pass.
  if (process.env.E2E_BUILD_MODE !== 'production') {
    throw new Error('[E2E] BLOCKED: E2E_BUILD_MODE=production is required for CSP evidence');
  }

  const violations: string[] = [];
  page.on('console', (message) => {
    const text = message.text();
    if (/Content Security Policy|Refused to (execute|apply)/i.test(text)) {
      violations.push(text);
    }
  });

  const response = await page.goto('/login', { waitUntil: 'networkidle' });
  expect(response).not.toBeNull();

  const csp = response!.headers()['content-security-policy'] ?? '';
  const nonce = csp.match(/script-src[^;]*'nonce-([^']+)'/)?.[1];
  expect(nonce, `script-src must contain a nonce. CSP: ${csp}`).toBeTruthy();
  expect(csp).toContain("'strict-dynamic'");
  expect(csp.match(/script-src[^;]*/)?.[0]).not.toContain('unsafe-inline');
  expect(response!.headers()['cache-control']).toContain('no-store');

  // Browsers hide the nonce *attribute* from CSS selectors after parsing;
  // the DOM `nonce` property is the observable value.
  const scriptNonces = await page.evaluate(() =>
    Array.from(document.querySelectorAll('script')).map((script) => script.nonce),
  );
  expect(scriptNonces.length).toBeGreaterThan(0);
  expect([...new Set(scriptNonces.filter(Boolean))]).toEqual([nonce]);

  // Hydration proof: react-hook-form validation only runs after React attaches.
  await page.getByRole('button', { name: 'Sign In', exact: true }).click();
  await expect(page.getByText('Please enter a valid email.')).toBeVisible({ timeout: 15000 });
  expect(violations).toEqual([]);
});
