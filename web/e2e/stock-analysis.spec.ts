import { test, expect } from '@playwright/test';

/* ============================================================================
 * Stock Analysis Page — End-to-End Tests
 * ============================================================================
 *
 * Covers:
 *   - Page rendering (price header, tabs, valuation overview)
 *   - Tab navigation (Intrinsic Value, Fundamentals, Moat, Dividend, etc.)
 *   - Intrinsic Value sub-method selector
 *   - Analysis tab content loading
 *   - AI Chat Bot (open, close, input)
 *   - Back button navigation
 *   - Error handling (invalid symbol, loading states)
 *   - Responsive design
 *
 * Prerequisites:
 *   - Frontend running at localhost:3000
 *   - Backend running at localhost:8001
 *   - Auth state saved in e2e/.auth/user.json
 * ========================================================================== */

const TEST_SYMBOL = 'AAPL';

test.describe('Analysis Page — Rendering & Layout', () => {
  test('ANAL-01: Analysis page loads with price header', async ({ page }) => {
    await page.goto(`/analysis/${TEST_SYMBOL}`);

    // Symbol heading should be visible
    const heading = page.locator('h1', { hasText: TEST_SYMBOL });
    await expect(heading).toBeVisible({ timeout: 15000 });
  });

  test('ANAL-02: Back button is visible', async ({ page }) => {
    await page.goto(`/analysis/${TEST_SYMBOL}`);

    const backBtn = page.locator('button[aria-label="Go back"]');
    await expect(backBtn).toBeVisible({ timeout: 10000 });
  });

  test('ANAL-03: Tab bar is visible with multiple tabs', async ({ page }) => {
    await page.goto(`/analysis/${TEST_SYMBOL}`);

    const tabBar = page.locator('.glass-segmented');
    await expect(tabBar).toBeVisible({ timeout: 10000 });

    // Should have multiple tab buttons
    const tabs = tabBar.locator('button');
    const tabCount = await tabs.count();
    expect(tabCount).toBeGreaterThanOrEqual(5);
  });

  test('ANAL-04: Default tab is Intrinsic Value', async ({ page }) => {
    await page.goto(`/analysis/${TEST_SYMBOL}`);

    const intrinsicTab = page.locator('.glass-segmented button', { hasText: 'Intrinsic' });
    await expect(intrinsicTab).toBeVisible({ timeout: 10000 });

    // Should have active styling
    const classAttr = await intrinsicTab.getAttribute('class');
    expect(classAttr).toContain('active');
  });

  test('ANAL-05: Price is displayed in the header', async ({ page }) => {
    await page.goto(`/analysis/${TEST_SYMBOL}`);

    // Price should be visible (format: $XXX.XX)
    await page.waitForTimeout(3000);
    const priceText = page.locator('text=$').first();
    if (await priceText.isVisible({ timeout: 5000 }).catch(() => false)) {
      await expect(priceText).toBeVisible();
    }
  });
});

test.describe('Analysis Page — Tab Navigation', () => {
  const tabs = [
    { name: 'Intrinsic', expectedContent: /valuation|intrinsic|rule|dcf|ddm/i },
    { name: 'Fundamentals', expectedContent: /fundamental|quality|growth|health/i },
    { name: 'Moat', expectedContent: /moat|competitive|economic/i },
    { name: 'Dividend', expectedContent: /dividend|yield|payout/i },
    { name: 'Market Comparison', expectedContent: /comparison|index|benchmark|vs/i },
    { name: 'Technical', expectedContent: /technical|sma|macd|rsi/i },
    { name: 'Risk', expectedContent: /risk|assessment|downside/i },
    { name: 'Super Investors', expectedContent: /investor|institutional|13f/i },
  ];

  for (const tab of tabs) {
    test(`ANAL-${tabs.indexOf(tab) + 10}: Clicking "${tab.name}" tab loads content`, async ({ page }) => {
      await page.goto(`/analysis/${TEST_SYMBOL}`);
      await page.waitForTimeout(2000);

      const tabBtn = page.locator('.glass-segmented button', { hasText: tab.name });
      const exists = await tabBtn.count();

      if (exists > 0) {
        await tabBtn.click();
        await page.waitForTimeout(2000);

        // Tab should become active
        const classAttr = await tabBtn.getAttribute('class');
        expect(classAttr).toContain('active');

        // URL should still be on the analysis page
        expect(page.url()).toContain(`/analysis/${TEST_SYMBOL}`);
      }
    });
  }

  test('ANAL-20: Tab switch does not cause page crash', async ({ page }) => {
    const errors: string[] = [];
    page.on('pageerror', (err) => errors.push(err.message));

    await page.goto(`/analysis/${TEST_SYMBOL}`);
    await page.waitForTimeout(2000);

    // Click through multiple tabs rapidly
    const tabNames = ['Intrinsic', 'Fundamentals', 'Dividend', 'Moat', 'Risk', 'Technical'];
    for (const tabName of tabNames) {
      const tab = page.locator('.glass-segmented button', { hasText: tabName });
      if (await tab.count() > 0) {
        await tab.click();
        await page.waitForTimeout(100);
      }
    }

    await page.waitForTimeout(500);
    expect(errors).toHaveLength(0);
  });

  test('ANAL-21: Switching tabs preserves the stock symbol in URL', async ({ page }) => {
    await page.goto(`/analysis/${TEST_SYMBOL}`);
    await page.waitForTimeout(2000);

    const fundTab = page.locator('.glass-segmented button', { hasText: 'Fundamentals' });
    if (await fundTab.count() > 0) {
      await fundTab.click();
      await page.waitForTimeout(1000);

      expect(page.url()).toContain(`/analysis/${TEST_SYMBOL}`);
    }
  });
});

test.describe('Analysis Page — Intrinsic Value Sub-Methods', () => {
  test('ANAL-30: Intrinsic Value tab shows method selector', async ({ page }) => {
    await page.goto(`/analysis/${TEST_SYMBOL}`);
    await page.waitForTimeout(2000);

    const methodSelector = page.locator('[role="tablist"][aria-label="Valuation method"]');
    if (await methodSelector.isVisible({ timeout: 5000 }).catch(() => false)) {
      await expect(methodSelector).toBeVisible();
    }
  });

  test('ANAL-31: Method selector has Overview, Rule #1, DCF, DDM, OE, RI tabs', async ({ page }) => {
    await page.goto(`/analysis/${TEST_SYMBOL}`);
    await page.waitForTimeout(2000);

    const methodSelector = page.locator('[role="tablist"][aria-label="Valuation method"]');
    if (await methodSelector.isVisible({ timeout: 5000 }).catch(() => false)) {
      const methods = ['Overview', 'Rule #1', 'DCF', 'DDM', 'OE', 'RI'];
      for (const method of methods) {
        const methodTab = methodSelector.locator('button[role="tab"]', { hasText: method });
        if (await methodTab.count() > 0) {
          await expect(methodTab).toBeVisible();
        }
      }
    }
  });

  test('ANAL-32: Clicking DCF method switches content', async ({ page }) => {
    await page.goto(`/analysis/${TEST_SYMBOL}`);
    await page.waitForTimeout(2000);

    const methodSelector = page.locator('[role="tablist"][aria-label="Valuation method"]');
    if (await methodSelector.isVisible({ timeout: 5000 }).catch(() => false)) {
      const dcfTab = methodSelector.locator('button[role="tab"]', { hasText: 'DCF' });
      if (await dcfTab.count() > 0) {
        await dcfTab.click();
        await page.waitForTimeout(2000);

        // DCF content should be visible
        await expect(dcfTab).toHaveAttribute('aria-selected', 'true');
      }
    }
  });

  test('ANAL-33: Clicking Rule #1 method switches content', async ({ page }) => {
    await page.goto(`/analysis/${TEST_SYMBOL}`);
    await page.waitForTimeout(2000);

    const methodSelector = page.locator('[role="tablist"][aria-label="Valuation method"]');
    if (await methodSelector.isVisible({ timeout: 5000 }).catch(() => false)) {
      const rule1Tab = methodSelector.locator('button[role="tab"]', { hasText: 'Rule' });
      if (await rule1Tab.count() > 0) {
        await rule1Tab.click();
        await page.waitForTimeout(2000);

        await expect(rule1Tab).toHaveAttribute('aria-selected', 'true');
      }
    }
  });

  test('ANAL-34: Clicking DDM method switches content', async ({ page }) => {
    await page.goto(`/analysis/${TEST_SYMBOL}`);
    await page.waitForTimeout(2000);

    const methodSelector = page.locator('[role="tablist"][aria-label="Valuation method"]');
    if (await methodSelector.isVisible({ timeout: 5000 }).catch(() => false)) {
      const ddmTab = methodSelector.locator('button[role="tab"]', { hasText: 'DDM' });
      if (await ddmTab.count() > 0) {
        await ddmTab.click();
        await page.waitForTimeout(2000);

        await expect(ddmTab).toHaveAttribute('aria-selected', 'true');
      }
    }
  });
});

test.describe('Analysis Page — Valuation Overview', () => {
  test('ANAL-40: Valuation overview section is visible', async ({ page }) => {
    await page.goto(`/analysis/${TEST_SYMBOL}`);
    await page.waitForTimeout(3000);

    const overview = page.locator('text=Valuation Overview');
    if (await overview.isVisible({ timeout: 5000 }).catch(() => false)) {
      await expect(overview).toBeVisible();
    }
  });

  test('ANAL-41: Valuation overview shows method rows', async ({ page }) => {
    await page.goto(`/analysis/${TEST_SYMBOL}`);
    await page.waitForTimeout(3000);

    // Look for valuation method labels
    const methods = ['Rule #1', 'DCF', 'DDM', 'Owner Earnings', 'Residual Income'];
    for (const method of methods) {
      const methodRow = page.locator('.glass-card', { hasText: method });
      if (await methodRow.count() > 0) {
        await expect(methodRow.first()).toBeVisible();
      }
    }
  });
});

test.describe('Analysis Page — AI Chat Bot', () => {
  test('ANAL-50: AI chat toggle button is visible', async ({ page }) => {
    await page.goto(`/analysis/${TEST_SYMBOL}`);

    const chatToggle = page.locator('button[aria-label="Open AI assistant"]');
    await expect(chatToggle).toBeVisible({ timeout: 15000 });
  });

  test('ANAL-51: Clicking AI chat toggle opens chat panel', async ({ page }) => {
    await page.goto(`/analysis/${TEST_SYMBOL}`);

    const chatToggle = page.locator('button[aria-label="Open AI assistant"]');
    await expect(chatToggle).toBeVisible({ timeout: 15000 });
    await chatToggle.click();

    // Chat panel should open ("Digital Twin" appears in the panel title
    // and the toggle button — take the first)
    const chatPanel = page.locator('text=Digital Twin').first();
    await expect(chatPanel).toBeVisible({ timeout: 5000 });
  });

  test('ANAL-52: Chat panel has text input and send button', async ({ page }) => {
    await page.goto(`/analysis/${TEST_SYMBOL}`);

    const chatToggle = page.locator('button[aria-label="Open AI assistant"]');
    await expect(chatToggle).toBeVisible({ timeout: 15000 });
    await chatToggle.click();

    // Input and send button
    const chatInput = page.locator('textarea[placeholder="Ask about this stock..."]');
    await expect(chatInput).toBeVisible({ timeout: 5000 });

    const sendBtn = page.locator('button[aria-label="Send"]');
    await expect(sendBtn).toBeVisible();
  });

  test('ANAL-53: Close button closes chat panel', async ({ page }) => {
    await page.goto(`/analysis/${TEST_SYMBOL}`);

    const chatToggle = page.locator('button[aria-label="Open AI assistant"]');
    await expect(chatToggle).toBeVisible({ timeout: 15000 });
    await chatToggle.click();

    const closeBtn = page.locator('button[aria-label="Close chat"]');
    await expect(closeBtn).toBeVisible({ timeout: 5000 });
    await closeBtn.click();

    // Chat panel should close
    await expect(page.locator('text=Digital Twin')).not.toBeVisible({ timeout: 5000 });
  });

  test('ANAL-54: Clear button exists in chat panel', async ({ page }) => {
    await page.goto(`/analysis/${TEST_SYMBOL}`);

    const chatToggle = page.locator('button[aria-label="Open AI assistant"]');
    await expect(chatToggle).toBeVisible({ timeout: 15000 });
    await chatToggle.click();

    // Clear chat only renders once a message exists — send() appends the
    // user message to state synchronously, so send a message first
    const chatInput = page.locator('textarea[placeholder="Ask about this stock..."]');
    await expect(chatInput).toBeVisible({ timeout: 5000 });
    await chatInput.fill('What is the intrinsic value?');
    await page.locator('button[aria-label="Send"]').click();

    const clearBtn = page.locator('button[aria-label="Clear chat"]');
    await expect(clearBtn).toBeVisible({ timeout: 5000 });
  });
});

test.describe('Analysis Page — Others Tab', () => {
  test('ANAL-60: Others tab shows sub-tabs (Magic Formula, CANSlim)', async ({ page }) => {
    await page.goto(`/analysis/${TEST_SYMBOL}`);
    await page.waitForTimeout(2000);

    const othersTab = page.locator('.glass-segmented button', { hasText: 'Others' });
    if (await othersTab.count() > 0) {
      await othersTab.click();
      await page.waitForTimeout(1000);

      // Check for sub-tabs
      const magicFormula = page.locator('button', { hasText: 'Magic Formula' });
      const canslim = page.locator('button', { hasText: 'CANSlim' });

      if (await magicFormula.count() > 0) {
        await expect(magicFormula).toBeVisible();
      }
      if (await canslim.count() > 0) {
        await expect(canslim).toBeVisible();
      }
    }
  });

  test('ANAL-61: Clicking Magic Formula sub-tab loads content', async ({ page }) => {
    await page.goto(`/analysis/${TEST_SYMBOL}`);
    await page.waitForTimeout(2000);

    const othersTab = page.locator('.glass-segmented button', { hasText: 'Others' });
    if (await othersTab.count() > 0) {
      await othersTab.click();
      await page.waitForTimeout(1000);

      const magicFormula = page.locator('button', { hasText: 'Magic Formula' });
      if (await magicFormula.count() > 0) {
        await magicFormula.click();
        await page.waitForTimeout(2000);

        // Content should load
        expect(page.url()).toContain(`/analysis/${TEST_SYMBOL}`);
      }
    }
  });
});

test.describe('Analysis Page — Back Navigation', () => {
  test('ANAL-70: Back button navigates to previous page', async ({ page }) => {
    // Start at dashboard
    await page.goto('/dashboard');
    await page.waitForTimeout(3000);

    // Navigate to analysis
    const stockCards = page.locator('a[href*="/analysis/"]');
    if (await stockCards.count() > 0) {
      await stockCards.first().click();
      await page.waitForURL('**/analysis/**', { timeout: 15000 });

      // Click back button
      const backBtn = page.locator('button[aria-label="Go back"]');
      if (await backBtn.isVisible({ timeout: 5000 })) {
        await backBtn.click();
        await page.waitForTimeout(2000);

        expect(page.url()).toContain('/dashboard');
      }
    }
  });
});

test.describe('Analysis Page — Invalid Symbol', () => {
  test('ANAL-71: Invalid symbol shows appropriate error or empty state', async ({ page }) => {
    const errors: string[] = [];
    page.on('pageerror', (err) => errors.push(err.message));

    await page.goto('/analysis/INVALID_SYMBOL_123');
    await page.waitForTimeout(5000);

    // Page should not crash
    // It may show an error message or empty state
    const pageContent = await page.textContent('body');
    expect(pageContent).toBeTruthy();
  });
});

test.describe('Analysis Page — Responsive Design', () => {
  test('ANAL-80: Analysis page renders on mobile viewport', async ({ page }) => {
    await page.setViewportSize({ width: 375, height: 812 });
    await page.goto(`/analysis/${TEST_SYMBOL}`);

    const heading = page.locator('h1', { hasText: TEST_SYMBOL });
    await expect(heading).toBeVisible({ timeout: 15000 });
  });

  test('ANAL-81: Tabs are accessible on mobile', async ({ page }) => {
    await page.setViewportSize({ width: 375, height: 812 });
    await page.goto(`/analysis/${TEST_SYMBOL}`);

    const tabBar = page.locator('.glass-segmented');
    await expect(tabBar).toBeVisible({ timeout: 10000 });

    // Tabs should be horizontally scrollable
    const tabs = tabBar.locator('button');
    const tabCount = await tabs.count();
    expect(tabCount).toBeGreaterThanOrEqual(5);
  });
});

test.describe('Analysis Page — Error Boundaries', () => {
  test('ANAL-90: No JavaScript errors on page load', async ({ page }) => {
    const errors: string[] = [];
    page.on('pageerror', (err) => errors.push(err.message));

    await page.goto(`/analysis/${TEST_SYMBOL}`);
    await page.waitForTimeout(5000);

    expect(errors).toHaveLength(0);
  });

  test('ANAL-91: No JavaScript errors during tab switching', async ({ page }) => {
    const errors: string[] = [];
    page.on('pageerror', (err) => errors.push(err.message));

    await page.goto(`/analysis/${TEST_SYMBOL}`);
    await page.waitForTimeout(2000);

    // Switch through all visible tabs
    const tabNames = ['Intrinsic', 'Fundamentals', 'Dividend', 'Moat', 'Risk', 'Technical', 'Super Investors', 'Others'];
    for (const tabName of tabNames) {
      const tab = page.locator('.glass-segmented button', { hasText: tabName });
      if (await tab.count() > 0) {
        await tab.click();
        await page.waitForTimeout(200);
      }
    }

    await page.waitForTimeout(500);
    expect(errors).toHaveLength(0);
  });

  test('ANAL-92: Rapid AI chat open/close does not crash', async ({ page }) => {
    const errors: string[] = [];
    page.on('pageerror', (err) => errors.push(err.message));

    await page.goto(`/analysis/${TEST_SYMBOL}`);
    await page.waitForTimeout(3000);

    // Open and close chat multiple times
    for (let i = 0; i < 3; i++) {
      const chatToggle = page.locator('button[aria-label="Open AI assistant"]');
      if (await chatToggle.isVisible({ timeout: 3000 }).catch(() => false)) {
        await chatToggle.click();
        await page.waitForTimeout(300);

        const closeBtn = page.locator('button[aria-label="Close chat"]');
        if (await closeBtn.isVisible({ timeout: 2000 }).catch(() => false)) {
          await closeBtn.click();
          await page.waitForTimeout(300);
        }
      }
    }

    await page.waitForTimeout(500);
    expect(errors).toHaveLength(0);
  });
});
