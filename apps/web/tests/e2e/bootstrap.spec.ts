import { expect, test } from '@playwright/test';

test('opens dashboard immediately and reaches API health in settings through same origin', async ({ page, request }) => {
  await page.goto('/');
  await expect(page.getByRole('heading', { name: 'Dashboard' })).toBeVisible();
  await expect(page.locator('input[type="password"]')).toHaveCount(0);
  await expect(page.getByRole('link', { name: /login|sign in/i })).toHaveCount(0);

  await page.goto('/settings#system-health');
  const health = page.getByRole('region', { name: 'System health', exact: true });
  await expect(health.getByText('Database connected')).toBeVisible();
  await expect(health.getByRole('button', { name: 'Check connection' })).toBeVisible();

  const response = await request.get('/api/v1/health');
  expect(response.status()).toBe(200);
  expect(await response.json()).toEqual({ status: 'ok', database: 'ready' });
});
