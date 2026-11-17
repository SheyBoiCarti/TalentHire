import { expect, test } from '@playwright/test';
test('opens dashboard immediately and reaches API health through same origin', async ({ page, request }) => {
  await page.goto('/');
  await expect(page.getByRole('heading', { name: 'Your local hiring workspace' })).toBeVisible();
  await expect(page.getByText('Database connected')).toBeVisible();
  await expect(page.getByRole('button', { name: 'Check connection' })).toBeVisible();
  await expect(page.locator('input[type="password"]')).toHaveCount(0);
  await expect(page.getByRole('link', { name: /login|sign in|vacancies|settings/i })).toHaveCount(0);
  const response = await request.get('/api/v1/health'); expect(response.status()).toBe(200); expect(await response.json()).toEqual({ status:'ok', database:'ready' });
});
