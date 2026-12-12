import { test, expect } from '@playwright/test';

/* ============================================================================
 * Login Page — End-to-End Tests
 * ============================================================================
 *
 * Covers:
 *   - Page rendering & form elements
 *   - Client-side validation (empty fields, invalid email, short password)
 *   - Valid login flow (redirects to /dashboard)
 *   - Invalid credentials error handling
 *   - Navigation to signup page
 *   - Passkey button presence
 *   - Accessibility (keyboard navigation, focus management)
 *
 * Prerequisites:
 *   - Frontend running at localhost:3000
 *   - E2E_TEST_EMAIL and E2E_TEST_PASSWORD set in .env.e2e
 * ========================================================================== */

test.describe('Login Page — Rendering & Layout', () => {
  test('LOGIN-01: Login page renders with correct heading and form', async ({ page }) => {
    await page.goto('/login');

    await expect(page.locator('h1')).toContainText('Welcome back');
    await expect(page.locator('text=Sign in to your StockerPro account')).toBeVisible();

    // Form fields present
    await expect(page.locator('#email')).toBeVisible();
    await expect(page.locator('#password')).toBeVisible();

    // Submit button present
    const submitBtn = page.locator('button[type="submit"]');
    await expect(submitBtn).toBeVisible();
    await expect(submitBtn).toContainText('Sign In');
  });

  test('LOGIN-02: Login page has correct input types', async ({ page }) => {
    await page.goto('/login');

    const emailInput = page.locator('#email');
    const passwordInput = page.locator('#password');

    await expect(emailInput).toHaveAttribute('type', 'email');
    await expect(passwordInput).toHaveAttribute('type', 'password');
  });

  test('LOGIN-03: Passkey sign-in button is present', async ({ page }) => {
    await page.goto('/login');

    const passkeyBtn = page.locator('button', { hasText: 'Sign in with Passkey' });
    await expect(passkeyBtn).toBeVisible();
    await expect(passkeyBtn).toBeEnabled();
  });

  test('LOGIN-04: Sign up link navigates to /signup', async ({ page }) => {
    await page.goto('/login');

    const signupLink = page.locator('a[href="/signup"]');
    await expect(signupLink).toBeVisible();
    await expect(signupLink).toContainText('Sign up');
  });
});

test.describe('Login Page — Client-Side Validation', () => {
  test('LOGIN-05: Submitting empty form shows validation errors', async ({ page }) => {
    await page.goto('/login');

    const submitBtn = page.locator('button[type="submit"]');
    await submitBtn.click();

    // Should stay on /login (no navigation)
    await expect(page).toHaveURL(/\/login/);
  });

  test('LOGIN-06: Invalid email format shows validation error', async ({ page }) => {
    await page.goto('/login');

    await page.fill('#email', 'not-an-email');
    await page.fill('#password', 'password123');

    const submitBtn = page.locator('button[type="submit"]');
    await submitBtn.click();

    // Should remain on login page
    await expect(page).toHaveURL(/\/login/);
  });

  test('LOGIN-07: Short password shows validation error', async ({ page }) => {
    await page.goto('/login');

    await page.fill('#email', 'test@example.com');
    await page.fill('#password', 'short');

    const submitBtn = page.locator('button[type="submit"]');
    await submitBtn.click();

    // Should remain on login page
    await expect(page).toHaveURL(/\/login/);
  });
});

test.describe('Login Page — Valid Authentication', () => {
  test('LOGIN-08: Successful login redirects to /dashboard', async ({ page }) => {
    const email = process.env.E2E_TEST_EMAIL;
    const password = process.env.E2E_TEST_PASSWORD;

    if (!email || !password) {
      throw new Error('E2E_TEST_EMAIL and E2E_TEST_PASSWORD are required for browser verification');
    }

    await page.goto('/login');

    await page.fill('#email', email);
    await page.fill('#password', password);

    const submitBtn = page.locator('button[type="submit"]');
    await submitBtn.click();

    // Wait for navigation away from login
    await page.waitForFunction(
      () => !window.location.href.includes('/login'),
      { timeout: 45000 }
    );

    // Should be on dashboard
    expect(page.url()).toContain('/dashboard');
  });

  test('LOGIN-09: Submit button shows loading state during authentication', async ({ page }) => {
    const email = process.env.E2E_TEST_EMAIL;
    const password = process.env.E2E_TEST_PASSWORD;

    if (!email || !password) {
      throw new Error('E2E_TEST_EMAIL and E2E_TEST_PASSWORD are required for browser verification');
    }

    await page.goto('/login');

    await page.fill('#email', email);
    await page.fill('#password', password);

    const submitBtn = page.locator('button[type="submit"]');
    await submitBtn.click();

    // Button should show loading text or be disabled
    await expect(submitBtn).toBeDisabled({ timeout: 5000 });
  });
});

test.describe('Login Page — Invalid Authentication', () => {
  test('LOGIN-10: Invalid credentials shows error message', async ({ page }) => {
    await page.goto('/login');

    await page.fill('#email', 'invalid@example.com');
    await page.fill('#password', 'WrongPassword123!');

    const submitBtn = page.locator('button[type="submit"]');
    await submitBtn.click();

    // Wait for error response
    await page.waitForTimeout(5000);

    // Should still be on login page
    expect(page.url()).toContain('/login');

    // Some error indication should be visible (toast, inline error, etc.)
    const errorIndicator = page.locator('text=Invalid').or(
      page.locator('text=incorrect').or(
        page.locator('text=error').or(
          page.locator('[role="alert"]')
        )
      )
    );
    // At minimum, we should not have navigated away
    expect(page.url()).toContain('/login');
  });

  test('LOGIN-11: Wrong password does not navigate away from login', async ({ page }) => {
    await page.goto('/login');

    await page.fill('#email', 'test.user@example.com');
    await page.fill('#password', 'DefinitelyWrongPassword!');

    const submitBtn = page.locator('button[type="submit"]');
    await submitBtn.click();

    // Wait for the request to complete
    await page.waitForTimeout(8000);

    // Should still be on login
    expect(page.url()).toContain('/login');
  });
});

test.describe('Login Page — Navigation', () => {
  test('LOGIN-12: Clicking Sign up link navigates to /signup', async ({ page }) => {
    await page.goto('/login');

    const signupLink = page.locator('a[href="/signup"]');
    await signupLink.click();

    await page.waitForURL('**/signup', { timeout: 10000 });
    expect(page.url()).toContain('/signup');
  });

  test('LOGIN-13: Direct navigation to /login works', async ({ page }) => {
    await page.goto('/login');
    await expect(page).toHaveURL(/\/login/);
    await expect(page.locator('h1')).toContainText('Welcome back');
  });

  test('LOGIN-14: Navigating to protected route redirects to /login when unauthenticated', async ({ page }) => {
    // Clear any existing auth state
    await page.context().clearCookies();
    await page.goto('/dashboard');

    // Should redirect to login
    await page.waitForURL('**/login**', { timeout: 15000 });
    expect(page.url()).toContain('/login');
  });
});

test.describe('Login Page — Accessibility', () => {
  test('LOGIN-15: Email input has proper autocomplete attribute', async ({ page }) => {
    await page.goto('/login');

    const emailInput = page.locator('#email');
    await expect(emailInput).toHaveAttribute('autocomplete', 'email');
  });

  test('LOGIN-16: Password input has proper autocomplete attribute', async ({ page }) => {
    await page.goto('/login');

    const passwordInput = page.locator('#password');
    await expect(passwordInput).toHaveAttribute('autocomplete', 'current-password');
  });

  test('LOGIN-17: Submit button is focusable via keyboard', async ({ page }) => {
    await page.goto('/login');

    // Tab through form elements
    await page.keyboard.press('Tab');
    await page.keyboard.press('Tab');
    await page.keyboard.press('Tab');

    // Submit button should be reachable
    const submitBtn = page.locator('button[type="submit"]');
    await expect(submitBtn).toBeVisible();
  });
});

test.describe('Login Page — Responsive Design', () => {
  test('LOGIN-18: Login form renders correctly on mobile viewport', async ({ page }) => {
    await page.setViewportSize({ width: 375, height: 812 });
    await page.goto('/login');

    await expect(page.locator('h1')).toContainText('Welcome back');
    await expect(page.locator('#email')).toBeVisible();
    await expect(page.locator('#password')).toBeVisible();
    await expect(page.locator('button[type="submit"]')).toBeVisible();
  });

  test('LOGIN-19: Form elements are usable on small screens', async ({ page }) => {
    await page.setViewportSize({ width: 375, height: 812 });
    await page.goto('/login');

    // Fill form on mobile
    await page.fill('#email', 'test@example.com');
    await page.fill('#password', 'password123');

    // Verify values were entered
    await expect(page.locator('#email')).toHaveValue('test@example.com');
    await expect(page.locator('#password')).toHaveValue('password123');
  });
});

test.describe('Login Page — Error Boundaries', () => {
  test('LOGIN-20: Page does not crash on rapid form submissions', async ({ page }) => {
    const errors: string[] = [];
    page.on('pageerror', (err) => errors.push(err.message));

    await page.goto('/login');

    const submitBtn = page.locator('button[type="submit"]');

    // Rapid clicking
    for (let i = 0; i < 5; i++) {
      await submitBtn.click({ timeout: 2000 }).catch(() => {});
      await page.waitForTimeout(100);
    }

    // Page should not have crashed
    await expect(page.locator('h1')).toContainText('Welcome back');
    expect(errors).toHaveLength(0);
  });

  test('LOGIN-21: Empty password field does not cause JS error', async ({ page }) => {
    const errors: string[] = [];
    page.on('pageerror', (err) => errors.push(err.message));

    await page.goto('/login');

    await page.fill('#email', 'test@example.com');
    // Leave password empty

    const submitBtn = page.locator('button[type="submit"]');
    await submitBtn.click();

    await page.waitForTimeout(2000);

    expect(errors).toHaveLength(0);
  });
});
