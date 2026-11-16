import { test, expect } from '@playwright/test';

test('Homepage loads correctly and navigates to Agents Swarm', async ({ page }) => {
  await page.goto('http://localhost:3000/');
  
  // Verify banner heading using semantic accessible role
  await expect(page.getByRole('heading', { name: 'Agentic Commerce Engine' }).first()).toBeVisible();

  // Click on the Agents swarm navigation
  await page.getByRole('link', { name: 'Agents' }).first().click();
  
  // Verify agents page
  await expect(page).toHaveURL(/.*agents/);
  await expect(page.getByText('Agent Swarm JSON-RPC Trace').first()).toBeVisible();
});

test('Catalog and Resolution pages render correctly', async ({ page }) => {
  await page.goto('http://localhost:3000/products');
  await expect(page.getByText('Merchant Inventory & Product Explorer').first()).toBeVisible();

  await page.goto('http://localhost:3000/resolution');
  await expect(page.getByText('Agentic Commerce AI Post-Purchase Resolution Agent').first()).toBeVisible();
});
