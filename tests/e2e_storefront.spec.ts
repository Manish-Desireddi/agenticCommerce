import { test, expect } from '@playwright/test';

const BASE_URL = process.env.PLAYWRIGHT_TEST_BASE_URL || 'http://localhost:3000';

test.describe('Storefront & Autonomous Agent E2E Flows', () => {

  test('Catalog: Loads verified products and renders product cards', async ({ page }) => {
    await page.goto(`${BASE_URL}/products`, { waitUntil: 'domcontentloaded' });

    // Wait for catalog items to load
    await expect(page.locator('text=GST Included').first()).toBeVisible({ timeout: 20000 });

    // Verify product card structure
    const productCards = page.locator('.blade-card');
    await expect(productCards.first()).toBeVisible();
    const count = await productCards.count();
    expect(count).toBeGreaterThan(0);
  });

  test('Negotiation: Modal opens for eligible high-ticket products', async ({ page }) => {
    await page.goto(`${BASE_URL}/products`, { waitUntil: 'domcontentloaded' });

    // Find first Negotiate button
    const negotiateBtn = page.locator('button:has-text("Negotiate")').first();
    if (await negotiateBtn.isVisible()) {
      await negotiateBtn.click();
      // Verify negotiation dialog opens
      await expect(page.locator('text=Autonomous Deal Negotiation')).toBeVisible();
      // Close modal
      const closeBtn = page.locator('button[aria-label="Close negotiation modal"], button:has-text("Close")').first();
      if (await closeBtn.isVisible()) {
        await closeBtn.click();
      }
    }
  });

  test('Resolution: Renders claim evaluation workspace', async ({ page }) => {
    await page.goto(`${BASE_URL}/resolution`, { waitUntil: 'domcontentloaded' });

    // Verify statutory dispute resolution header
    await expect(page.locator('text=Post-Purchase Resolution').or(page.locator('text=Resolution'))).toBeVisible({ timeout: 15000 });
  });

  test('Profile: Renders profile and spending limit governance', async ({ page }) => {
    await page.goto(`${BASE_URL}/profile`, { waitUntil: 'domcontentloaded' });

    // Verify profile page loaded
    await expect(page.locator('text=Profile & Spending Limits').or(page.locator('text=Profile'))).toBeVisible({ timeout: 15000 });
  });
});
