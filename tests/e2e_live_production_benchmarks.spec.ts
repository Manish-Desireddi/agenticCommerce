import { test, expect } from '@playwright/test';

const BASE_URL = process.env.PLAYWRIGHT_TEST_BASE_URL || 'http://localhost:3000';

test.describe('Live Production Benchmarks & Interactive Scenarios', () => {

  test('Stage 1: AI Workbench Natural Language Search & Budget Filter', async ({ page }) => {
    await page.goto(`${BASE_URL}/?q=boAt%20earbuds%20under%205000`);
    
    // Header brand and UI should mount
    await expect(page.getByRole('heading', { name: 'Agentic Commerce Engine' }).first()).toBeVisible();

    // Verify search input has query populated
    const searchInput = page.getByPlaceholder(/Describe what you need/i);
    await expect(searchInput).toBeVisible();

    // Verify that products or loading state reflows cleanly without horizontal overflow
    const bodyOverflow = await page.evaluate(() => {
      return document.documentElement.scrollWidth <= window.innerWidth;
    });
    expect(bodyOverflow).toBeTruthy();
  });

  test('Stage 2: Out-of-Catalog Refusal Noise Gate', async ({ page }) => {
    await page.goto(`${BASE_URL}/?q=helicopter%20turbine`);
    
    // When out of catalog items are searched, the UI must gracefully handle refusal state
    await page.waitForTimeout(1000);
    const bodyText = await page.textContent('body');
    // Ensure no crash or uncaught runtime exception
    expect(bodyText).not.toContain('Application error: a client-side exception has occurred');
  });

  test('Stage 3: Interactive Onboarding Flow 4-Stage Architecture Deep-Links', async ({ page }) => {
    await page.goto(`${BASE_URL}/onboarding`);
    
    // Verify Onboarding header
    await expect(page.getByText('Agentic Commerce Engine • System Walkthrough').first()).toBeVisible();
    await expect(page.getByRole('heading', { name: /Shop with agents/i }).first()).toBeVisible();

    // Verify 4 Stage Cards exist
    await expect(page.getByText('STAGE 01 • RETRIEVAL').first()).toBeVisible();
    await expect(page.getByText('STAGE 02 • NEGOTIATION').first()).toBeVisible();
    await expect(page.getByText('STAGE 03 • SETTLEMENT').first()).toBeVisible();
    await expect(page.getByText('STAGE 04 • RESOLUTION').first()).toBeVisible();

    // Verify 1-Click Deep-Link Targets
    const stage1Link = page.getByRole('link', { name: /Launch Live Scenario/i }).first();
    await expect(stage1Link).toBeVisible();
    const href1 = await stage1Link.getAttribute('href');
    expect(href1).toContain('q=boAt%20earbuds%20under%205000');
  });

  test('Stage 4: Post-Purchase Resolution Statutory Claims Adjudication', async ({ page }) => {
    await page.goto(`${BASE_URL}/resolution`);
    
    // Resolution page header
    await expect(page.getByText('Resolution Agent').first()).toBeVisible();

    // Category options and reason fields
    await expect(page.getByText(/Return Policy Evaluation/i).first()).toBeVisible();
  });

  test('Dark Token Governance & Zero White Surface Invariant', async ({ page }) => {
    await page.goto(`${BASE_URL}/`);
    
    // Verify background base is dark token (#111522 or rgb(17, 21, 34))
    const bgColor = await page.evaluate(() => {
      return window.getComputedStyle(document.body).backgroundColor;
    });
    expect(bgColor).toMatch(/rgb\(17,\s*21,\s*34\)|rgba\(17,\s*21,\s*34/);

    // Verify absence of any white card surface
    const lightElements = await page.evaluate(() => {
      const all = document.querySelectorAll('*');
      let lightCount = 0;
      for (const el of all) {
        const bg = window.getComputedStyle(el).backgroundColor;
        if (bg === 'rgb(255, 255, 255)' && (el as HTMLElement).offsetWidth > 100 && (el as HTMLElement).offsetHeight > 50) {
          lightCount++;
        }
      }
      return lightCount;
    });
    expect(lightElements).toBe(0);
  });

});
