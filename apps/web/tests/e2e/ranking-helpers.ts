import { expect, type Page } from '@playwright/test';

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
  await model.locator('#llm-model').fill('synthetic-v1');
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
  await expect(page.getByRole('heading', { name: title, exact: true })).toBeVisible();
  await expect(page.getByRole('tab', { name: 'Applicants' })).toHaveAttribute('aria-selected', 'true');
}

export async function addSkillCriterion(page: Page, name: string, skill = name) {
  await page.getByRole('tab', { name: 'Criteria' }).click();
  await page.getByRole('button', { name: 'Add a criterion' }).click();
  await page.getByLabel('Criterion 1 name').fill(name);
  await page.getByLabel('Criterion 1 skill').fill(skill);
}

export async function addManualApplicant(page: Page, name: string) {
  const add = page.getByRole('button', { name: 'Add a candidate manually', exact: true });
  if (!(await page.getByLabel('New candidate name').isVisible())) await add.click();
  await page.getByLabel('New candidate name').fill(name);
  await page.getByRole('button', { name: 'Create and attach' }).click();
  await expect(page.getByText('Candidate created and attached to this vacancy.')).toBeVisible();
}
