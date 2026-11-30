import { expect, test } from '@playwright/test';
import { activateLanguageModel, addManualApplicant, addSkillCriterion, clearSettings, createVacancy } from './ranking-helpers';

test.beforeEach(async ({ page }) => clearSettings(page));

test('keeps active criteria and manual applicants when the last draft criterion is removed', async ({ page }) => {
  await createVacancy(page, 'Synthetic manual vacancy', 'Synthetic vacancy used only for local tests.');
  await addSkillCriterion(page, 'SQL');
  await page.getByRole('button', { name: 'Save criteria draft' }).click();
  await expect(page.getByText('Criteria draft saved.')).toBeVisible();
  await page.getByRole('button', { name: 'Use these criteria' }).click();
  const active = page.getByRole('region', { name: 'Active criteria · Version 1' });
  await expect(active.getByText('SQL', { exact: true }).first()).toBeVisible();

  await page.getByRole('button', { name: 'Edit SQL' }).click();
  await page.getByRole('button', { name: 'Remove criterion 1' }).click();
  await expect(page.getByRole('button', { name: 'Use these criteria' })).toBeDisabled();
  await expect(page.getByRole('button', { name: 'Add a criterion' })).toBeVisible();
  await expect(active).toBeVisible();
  await page.getByRole('button', { name: 'Save criteria draft' }).click();
  await expect(page.getByText('Criteria draft saved.')).toBeVisible();
  await expect(active).toBeVisible();

  await page.getByRole('tab', { name: 'Applicants' }).click();
  await addManualApplicant(page, 'Synthetic One');
  await page.getByRole('button', { name: 'View all applicants' }).click();
  await expect(page.getByRole('table', { name: 'Applicant matches' }).getByText('Synthetic One')).toBeVisible();
  await page.reload();
  await page.getByRole('tab', { name: 'Criteria' }).click();
  await expect(active).toBeVisible();
  await expect(page.getByRole('button', { name: 'Use these criteria' })).toBeDisabled();
});

test('saves alternative skills on a single criterion', async ({ page }) => {
  await createVacancy(page, `Frontend alternatives ${Date.now()}`);
  await addSkillCriterion(page, 'Frontend development', 'React');
  await page.getByRole('button', { name: 'Edit Frontend development' }).click();
  const dialog = page.getByRole('dialog', { name: 'Edit criterion' });
  const alternatives = dialog.getByLabel('Alternative skills (optional)');
  await alternatives.fill('Angular\nVue.js');
  await dialog.getByRole('button', { name: 'Done' }).click();
  await page.getByRole('button', { name: 'Use these criteria' }).click();
  const active = page.getByRole('region', { name: 'Active criteria · Version 1' });
  await expect(active.getByText('React or Angular or Vue.js', { exact: true })).toBeVisible();

  await page.reload();
  await page.getByRole('tab', { name: 'Criteria' }).click();
  await expect(active.getByText('React or Angular or Vue.js', { exact: true })).toBeVisible();
  await page.getByRole('button', { name: 'Edit Frontend development' }).click();
  await expect(dialog.getByLabel('Alternative skills (optional)')).toHaveValue('Angular\nVue.js');
});

test('activates a demonstrated experience criterion', async ({ page }) => {
  await createVacancy(page, `Backend experience ${Date.now()}`);
  await addSkillCriterion(page, 'Backend API experience');
  await page.getByRole('button', { name: 'Edit Backend API experience' }).click();
  const dialog = page.getByRole('dialog', { name: 'Edit criterion' });
  await dialog.getByLabel('Criterion 1 strategy').selectOption('requirement_evidence');
  await dialog.getByLabel('Requirement to look for').fill('Built or maintained backend APIs');
  await dialog.getByRole('button', { name: 'Done' }).click();
  await page.getByRole('button', { name: 'Use these criteria' }).click();
  const active = page.getByRole('region', { name: 'Active criteria · Version 1' });
  await expect(active.getByText('Built or maintained backend APIs', { exact: true })).toBeVisible();

  await page.reload();
  await page.getByRole('tab', { name: 'Criteria' }).click();
  await page.getByRole('button', { name: 'Edit Backend API experience' }).click();
  await expect(dialog.getByLabel('Criterion 1 strategy')).toHaveValue('requirement_evidence');
  await expect(dialog.getByLabel('Requirement to look for')).toHaveValue('Built or maintained backend APIs');
});

test('adds suggestions once, dismisses individual suggestions, and preserves the draft when clearing', async ({ page }) => {
  await activateLanguageModel(page);
  await createVacancy(page, 'Suggested role', 'SQL development experience required.');
  await page.getByRole('tab', { name: 'Criteria' }).click();
  await page.getByRole('button', { name: 'Suggest criteria' }).click();
  const modal = page.getByRole('dialog', { name: 'Suggestions from job description' });
  const suggestions = modal.getByRole('list', { name: 'Suggested criteria list' });
  const add = suggestions.getByRole('button', { name: 'Add SQL' });
  await expect(add).toBeVisible({ timeout: 20_000 });
  await expect(suggestions.getByText('“SQL development experience required.”')).toBeVisible();
  await add.click();
  await add.click();
  await suggestions.getByRole('checkbox', { name: 'SQL' }).check();
  await modal.getByRole('button', { name: 'Add selected' }).click();

  await suggestions.getByRole('button', { name: 'Dismiss SQL' }).click();
  await expect(add).toHaveCount(0);
  await modal.getByRole('button', { name: 'Done' }).click();
  await expect(page.getByRole('list', { name: 'Criteria draft list' }).getByRole('listitem')).toHaveCount(1);
  await expect(page.getByRole('list', { name: 'Criteria draft list' })).toContainText('SQL');

  await page.getByRole('button', { name: 'Suggest criteria' }).click();
  await expect(add).toBeVisible({ timeout: 20_000 });
  await modal.getByRole('button', { name: 'Clear suggestions' }).click();
  await expect(add).toHaveCount(0);
  await modal.getByRole('button', { name: 'Done' }).click();
  await expect(page.getByRole('list', { name: 'Criteria draft list' })).toContainText('SQL');
  await expect(page.getByRole('button', { name: 'Use these criteria' })).toBeEnabled();
  await page.getByRole('button', { name: 'Use these criteria' }).click();
  await expect(page.getByRole('heading', { name: 'Active criteria · Version 1' })).toBeVisible();
});

test('blocks suggestions copied before a description revision', async ({ page }) => {
  await activateLanguageModel(page);
  await createVacancy(page, `Revised suggested role ${Date.now()}`, 'SQL development experience required.');
  await page.getByRole('tab', { name: 'Criteria' }).click();
  await page.getByRole('button', { name: 'Suggest criteria' }).click();
  const modal = page.getByRole('dialog', { name: 'Suggestions from job description' });
  const add = modal.getByRole('button', { name: 'Add SQL', exact: true });
  await expect(add).toBeVisible({ timeout: 20_000 });
  await add.click();
  await modal.getByRole('button', { name: 'Done' }).click();
  await expect(page.getByRole('list', { name: 'Criteria draft list' })).toContainText('SQL');

  await page.getByRole('tab', { name: 'Overview' }).click();
  await page.getByRole('button', { name: 'Edit vacancy', exact: true }).click();
  await page.getByLabel('Description', { exact: true }).fill('Python development experience required.');
  await page.getByRole('button', { name: 'Save description' }).click();
  await expect(page.getByText('Vacancy saved.')).toBeVisible();
  await page.keyboard.press('Escape');
  await page.getByRole('tab', { name: 'Criteria' }).click();
  await page.getByRole('button', { name: 'Review suggestions' }).click();
  await expect(add).toBeDisabled();
  await modal.getByRole('button', { name: 'Done' }).click();
  await expect(page.getByRole('button', { name: 'Save criteria draft' })).toBeDisabled();
  await expect(page.getByRole('button', { name: 'Use these criteria' })).toBeDisabled();
  await page.getByRole('button', { name: 'Remove outdated suggestions' }).click();
  await expect(page.getByRole('list', { name: 'Criteria draft list' })).toHaveCount(0);
});

test('deletes a vacancy from the overview tab while preserving candidate profiles', async ({ page }) => {
  const stamp = Date.now();
  const title = `Overview Delete Role ${stamp}`;
  const candidateName = `Preserved Applicant ${stamp}`;
  await createVacancy(page, title, 'Role with active criteria and an applicant.');
  const vacancyPath = new URL(page.url()).pathname;

  await addSkillCriterion(page, 'SQL');
  await page.getByRole('button', { name: 'Use these criteria' }).click();
  await expect(page.getByRole('heading', { name: 'Active criteria · Version 1' })).toBeVisible();

  await page.getByRole('tab', { name: 'Applicants' }).click();
  await addManualApplicant(page, candidateName);
  await page.getByRole('button', { name: 'View all applicants' }).click();
  const row = page.getByRole('table', { name: 'Applicant matches' }).locator('tbody tr').filter({ hasText: candidateName });
  await row.getByLabel('Applicant actions', { exact: true }).click();
  const candidateHref = (await row.getByRole('link', { name: 'Candidate profile' }).getAttribute('href'))!.split('?')[0];

  await page.getByRole('tab', { name: 'Overview' }).click();
  const removal = page.getByRole('region', { name: 'Vacancy removal' });
  await expect(removal).toBeVisible();
  await removal.getByRole('button', { name: 'Delete vacancy' }).click();

  const dialog = page.getByRole('dialog', { name: 'Delete vacancy' });
  await expect(dialog).toBeVisible();
  await expect(dialog).toContainText(title);
  await dialog.getByRole('button', { name: 'Cancel' }).click();
  await expect(dialog).toHaveCount(0);
  await expect(page).toHaveURL(new RegExp(`${vacancyPath}\\?tab=overview$`));

  await removal.getByRole('button', { name: 'Delete vacancy' }).click();
  await dialog.getByRole('button', { name: 'Delete vacancy' }).click();

  await expect(page).toHaveURL(/\/vacancies$/);
  await expect(page.getByRole('status').filter({ hasText: `${title} deleted.` })).toBeVisible();
  await expect(page.getByRole('table', { name: 'Vacancy list' }).getByRole('link', { name: title, exact: true })).toHaveCount(0);

  const missing = await page.request.get(`/api/v1${vacancyPath}`);
  expect(missing.status()).toBe(404);

  // Candidate profile remains intact without the deleted vacancy link.
  await page.goto(candidateHref);
  await expect(page.getByRole('heading', { name: candidateName })).toBeVisible();
  await expect(page.getByRole('region', { name: 'Linked vacancies', exact: true })).toContainText('No linked vacancies.');
});

test('deletes a vacancy from the vacancy list, handles errors, and stays responsive on mobile', async ({ page }) => {
  const stamp = Date.now();
  const title = `List Delete Role ${stamp}`;
  await createVacancy(page, title, 'Role deleted from the list.');
  await page.goto('/vacancies');

  const table = page.getByRole('table', { name: 'Vacancy list' });
  const deleteButton = table.getByRole('button', { name: `Delete ${title}`, exact: true });
  await expect(deleteButton).toBeVisible();

  await page.setViewportSize({ width: 390, height: 844 });
  const box = await deleteButton.boundingBox();
  expect(box?.height ?? 0).toBeGreaterThanOrEqual(44);
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);

  await deleteButton.click();
  const dialog = page.getByRole('dialog', { name: 'Delete vacancy' });
  await expect(dialog).toBeVisible();
  await expect(dialog).toContainText(title);

  await page.route('**/api/v1/vacancies/*', (route) => {
    if (route.request().method() !== 'DELETE') return route.fallback();
    return route.fulfill({ status: 500 });
  });
  await dialog.getByRole('button', { name: 'Delete vacancy' }).click();
  await expect(dialog.getByRole('alert')).toBeVisible();
  await page.unroute('**/api/v1/vacancies/*');

  await dialog.getByRole('button', { name: 'Delete vacancy' }).click();
  await expect(dialog).toHaveCount(0);
  await expect(page.getByRole('status').filter({ hasText: `${title} deleted.` })).toBeVisible();
  await expect(table.getByRole('link', { name: title, exact: true })).toHaveCount(0);

  await page.reload();
  await expect(table.getByRole('link', { name: title, exact: true })).toHaveCount(0);
});
