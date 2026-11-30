import { expect, type Page } from '@playwright/test';
import { join } from 'node:path';

export async function clearSettings(page: Page) {
  const response = await page.request.get('/api/v1/settings');
  expect(response.ok()).toBeTruthy();
  const settings = await response.json();
  for (const capability of ['llm', 'embedding'] as const) {
    const cleared = await page.request.delete(`/api/v1/settings/${capability}`, {
      data: { expected_revision: settings[capability].revision },
    });
    expect(cleared.ok()).toBeTruthy();
  }
}

export async function activateLanguageModel(page: Page) {
  await page.goto('/settings');
  const model = page.getByRole('form', { name: 'Language model settings' });
  await model.locator('#llm-provider').selectOption('mock');
  await model.getByLabel('Model').fill('synthetic-v1');
  await model.locator('#llm-hosted').uncheck();
  await model.getByRole('button', { name: 'Save and activate' }).click();
  await expect(model.getByText('Settings saved and active.')).toBeVisible();
}

export async function createVacancy(page: Page, title: string, description = '') {
  await page.goto('/vacancies');
  await page.getByRole('button', { name: 'New vacancy', exact: true }).click();
  await page.getByLabel('Vacancy title').fill(title);
  await page.getByLabel('Description (optional)').fill(description);
  await page.getByRole('button', { name: 'Create vacancy' }).click();
  await page.getByRole('table', { name: 'Vacancy list' }).getByRole('link', { name: title, exact: true }).click();
  await expect(page.getByRole('heading', { name: title, exact: true, level: 1 })).toBeVisible();
  await expect(page.getByRole('tab', { name: 'Overview' })).toHaveAttribute('aria-selected', 'true');
}

export async function addSkillCriterion(page: Page, name: string, skill = name) {
  await page.getByRole('tab', { name: 'Criteria' }).click();
  await page.getByRole('button', { name: 'Add a criterion' }).click();
  const dialog = page.getByRole('dialog', { name: 'Add criterion' });
  await dialog.getByLabel('Criterion 1 name').fill(name);
  await dialog.getByLabel('Criterion 1 skill').fill(skill);
  await dialog.getByRole('button', { name: 'Done' }).click();
}

export async function addManualApplicant(page: Page, name: string) {
  const add = page.getByRole('button', { name: 'Add a candidate manually', exact: true });
  await add.click();
  const intake = page.getByRole('dialog', { name: 'Add a candidate manually' });
  await intake.getByLabel('New candidate name').fill(name);
  await intake.getByRole('button', { name: 'Create and attach' }).click();
  await expect(intake.getByText('Candidate created and attached to this vacancy.')).toBeVisible();
  await intake.getByRole('button', { name: 'Close', exact: true }).click();
  await expect(add).toBeFocused();
}

export async function captureWorkspace(page: Page, name: string, width: number) {
  const result = await page.evaluate(() => document.documentElement.scrollWidth);
  expect(result, `${name} reflows at ${width}px`).toBeLessThanOrEqual(width);
  const dialog = page.getByRole('dialog');
  if (await dialog.count()) {
    const popup = await dialog.evaluate((element) => ({ width: element.clientWidth, content: element.scrollWidth }));
    expect(popup.content, `${name} dialog reflows at ${width}px`).toBeLessThanOrEqual(popup.width);
  } else if (process.env.TALENTHIRE_SCREENSHOTS) {
    await page.evaluate(() => window.scrollTo(0, 0));
  }
  const folder = process.env.TALENTHIRE_SCREENSHOTS;
  if (folder) {
    await page.screenshot({ path: join(folder, `${width}-${name}.png`), animations: 'disabled' });
  }
}
