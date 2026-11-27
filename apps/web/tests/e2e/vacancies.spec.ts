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
  const alternatives = page.getByLabel('Alternative skills (optional)');
  await alternatives.fill('Angular\nVue.js');
  await page.getByRole('button', { name: 'Use these criteria' }).click();
  const active = page.getByRole('region', { name: 'Active criteria · Version 1' });
  await expect(active.getByText('React or Angular or Vue.js', { exact: true })).toBeVisible();

  await page.reload();
  await page.getByRole('tab', { name: 'Criteria' }).click();
  await expect(active.getByText('React or Angular or Vue.js', { exact: true })).toBeVisible();
  await page.getByRole('button', { name: 'Edit Frontend development' }).click();
  await expect(alternatives).toHaveValue('Angular\nVue.js');
});

test('activates a demonstrated experience criterion', async ({ page }) => {
  await createVacancy(page, `Backend experience ${Date.now()}`);
  await addSkillCriterion(page, 'Backend API experience');
  await page.getByLabel('Criterion 1 strategy').selectOption('work_evidence');
  await page.getByLabel('Work to look for').fill('Built or maintained backend APIs');
  await page.getByRole('button', { name: 'Use these criteria' }).click();
  const active = page.getByRole('region', { name: 'Active criteria · Version 1' });
  await expect(active.getByText('Built or maintained backend APIs', { exact: true })).toBeVisible();

  await page.reload();
  await page.getByRole('tab', { name: 'Criteria' }).click();
  await page.getByRole('button', { name: 'Edit Backend API experience' }).click();
  await expect(page.getByLabel('Criterion 1 strategy')).toHaveValue('work_evidence');
  await expect(page.getByLabel('Work to look for')).toHaveValue('Built or maintained backend APIs');
});

test('adds suggestions once, dismisses individual suggestions, and preserves the draft when clearing', async ({ page }) => {
  await activateLanguageModel(page);
  await createVacancy(page, 'Suggested role', 'SQL development experience required.');
  await page.getByRole('tab', { name: 'Criteria' }).click();
  await page.getByRole('button', { name: 'Suggest criteria' }).click();
  const suggestions = page.getByRole('list', { name: 'Suggested criteria list' });
  const add = suggestions.getByRole('button', { name: 'Add SQL' });
  await expect(add).toBeVisible({ timeout: 20_000 });
  await expect(suggestions.getByText('“SQL development experience required.”')).toBeVisible();
  await add.click();
  await add.click();
  await suggestions.getByRole('checkbox', { name: 'SQL' }).check();
  await page.getByRole('button', { name: 'Add selected' }).click();
  await expect(page.getByLabel('Criterion 1 name')).toHaveValue('SQL');
  await expect(page.getByLabel('Criterion 2 name')).toHaveCount(0);

  await suggestions.getByRole('button', { name: 'Dismiss SQL' }).click();
  await expect(add).toHaveCount(0);
  await page.getByRole('button', { name: 'Suggest criteria' }).click();
  await expect(add).toBeVisible({ timeout: 20_000 });
  await page.getByRole('button', { name: 'Clear suggestions' }).click();
  await expect(add).toHaveCount(0);
  await expect(page.getByLabel('Criterion 1 name')).toHaveValue('SQL');
  await expect(page.getByRole('button', { name: 'Use these criteria' })).toBeEnabled();
  await page.getByRole('button', { name: 'Use these criteria' }).click();
  await expect(page.getByRole('heading', { name: 'Active criteria · Version 1' })).toBeVisible();
});

test('blocks suggestions copied before a description revision', async ({ page }) => {
  await activateLanguageModel(page);
  await createVacancy(page, `Revised suggested role ${Date.now()}`, 'SQL development experience required.');
  await page.getByRole('tab', { name: 'Criteria' }).click();
  await page.getByRole('button', { name: 'Suggest criteria' }).click();
  const add = page.getByRole('button', { name: 'Add SQL', exact: true });
  await expect(add).toBeVisible({ timeout: 20_000 });
  await add.click();
  await expect(page.getByLabel('Criterion 1 name')).toHaveValue('SQL');

  await page.getByRole('tab', { name: 'Overview' }).click();
  await page.getByLabel('Description', { exact: true }).fill('Python development experience required.');
  await page.getByRole('button', { name: 'Save description' }).click();
  await expect(page.getByText('Vacancy saved.')).toBeVisible();
  await page.getByRole('tab', { name: 'Criteria' }).click();
  await expect(add).toBeDisabled();
  await expect(page.getByRole('button', { name: 'Save criteria draft' })).toBeDisabled();
  await expect(page.getByRole('button', { name: 'Use these criteria' })).toBeDisabled();
  await page.getByRole('button', { name: 'Remove outdated suggestions' }).click();
  await expect(page.getByLabel('Criterion 1 name')).toHaveCount(0);
});
