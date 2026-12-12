import { test, expect } from '@playwright/test';

// Former temporary probe file. It now runs a real smoke assertion instead of a
// skipped placeholder so a full G6 run can honestly report zero skips.
test('login page is reachable after probe removal', async ({ page }) => {
  await page.goto('/login');
  await expect(page.locator('h1')).toContainText('Welcome back');
  await expect(page.locator('#email')).toBeVisible();
});
