import { expect, test } from '@playwright/test';
import { createVacancy } from './ranking-helpers';

for (const path of ['/', '/vacancies', '/settings']) {
  test(`workspace landmarks and keyboard entry on ${path}`, async ({ page }) => {
    await page.goto(path);
    await expect(page.getByRole('main')).toHaveCount(1);
    await expect(page.getByRole('navigation', { name: 'Workspace' })
      .getByRole('link', { name: 'Dashboard' })).toBeVisible();
    await page.keyboard.press('Tab');
    await expect(page.getByRole('link', { name: 'Skip to content' })).toBeFocused();
    await page.keyboard.press('Enter');
    await expect(page.getByRole('main')).toBeFocused();
    await page.setViewportSize({ width: 320, height: 780 });
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(320);
  });
}

test('vacancy creation opens on demand and restores focus to the new row', async ({ page }) => {
  await page.goto('/vacancies');
  await expect(page.getByLabel('Vacancy title')).toBeHidden();
  await page.getByRole('button', { name: 'New vacancy', exact: true }).click();
  await expect(page.getByLabel('Vacancy title')).toBeFocused();
  await page.getByLabel('Vacancy title').fill('Unsaved vacancy');
  await page.getByRole('button', { name: 'Close new vacancy form' }).click();
  await page.getByRole('button', { name: 'New vacancy', exact: true }).click();
  await expect(page.getByLabel('Vacancy title')).toHaveValue('Unsaved vacancy');

  await page.getByRole('link', { name: 'Dashboard', exact: true }).click();
  await page.getByRole('link', { name: 'New vacancy', exact: true }).click();
  await expect(page.getByLabel('Vacancy title')).toBeFocused();
  const table = page.getByRole('table', { name: 'Vacancy list' });
  await expect(table).toBeVisible();
  const form = page.getByRole('form', { name: 'New vacancy' });
  const title = `Redesign vacancy ${Date.now()}`;
  await form.getByLabel('Vacancy title').fill(title);
  await page.route('**/api/v1/vacancies', async (route) => {
    if (route.request().method() !== 'POST') return route.fallback();
    await route.fulfill({ status: 503 });
  });
  await form.getByRole('button', { name: 'Create vacancy' }).click();
  await expect(form.getByRole('alert')).toBeVisible();
  await expect(form.getByLabel('Vacancy title')).toHaveValue(title);
  await page.unroute('**/api/v1/vacancies');
  await form.getByRole('button', { name: 'Create vacancy' }).click();
  const link = table.getByRole('link', { name: title, exact: true });
  await expect(link).toBeFocused();
  await expect(form).toBeHidden();
});

test('vacancy editing keeps overview and criteria in their own regions', async ({ page }) => {
  await createVacancy(page, `Vacancy setup ${Date.now()}`, 'Original description');
  await expect(page.getByRole('button', { name: 'Upload CVs', exact: true })).toBeVisible();
  await expect(page.getByRole('button', { name: 'Add a candidate manually', exact: true })).toBeVisible();
  await expect(page.getByRole('region', { name: 'CV upload' })).toBeHidden();
  await expect(page.getByRole('region', { name: 'Manual candidate intake' })).toBeHidden();
  await page.getByRole('tab', { name: 'Overview' }).click();
  const form = page.getByRole('form', { name: 'Vacancy description' });
  await expect(form).toBeVisible();
  await expect(page.getByRole('region', { name: 'Applicant progress' })).toBeVisible();
  await form.getByLabel('Description', { exact: true }).fill('Revised description');
  await page.getByRole('tab', { name: 'Criteria' }).click();
  await expect(page.getByRole('region', { name: 'Suggestions from job description' })).toBeVisible();
  await expect(page.getByRole('region', { name: 'Active criteria' })).toContainText('No active criteria');
  await page.getByRole('tab', { name: 'Overview' }).click();
  await expect(form.getByLabel('Description', { exact: true })).toHaveValue('Revised description');
  await form.getByRole('button', { name: 'Save description' }).click();
  await expect(form.getByText('Vacancy saved.')).toBeVisible();
  page.once('dialog', (dialog) => dialog.accept());
  await form.getByRole('button', { name: 'Close vacancy' }).click();
  await expect(form.getByText('Vacancy closed.')).toBeVisible();
  await form.getByRole('button', { name: 'Reopen vacancy' }).click();
  await expect(form.getByText('Vacancy reopened.')).toBeVisible();
});
