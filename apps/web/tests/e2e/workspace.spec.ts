import { expect, test } from '@playwright/test';
import { activateLanguageModel, clearSettings, createVacancy } from './ranking-helpers';

test('handles CVs before active criteria, mixed uploads, replacement, and full-pool search', async ({ page }) => {
  await clearSettings(page);
  await createVacancy(page, 'Workspace batch recovery', 'Looking for SQL skills.');
  const vacancy = new URL(page.url()).pathname;
  await expect(page.getByRole('button', { name: 'Upload CVs', exact: true })).toBeDisabled();

  await activateLanguageModel(page);
  await page.goto(vacancy);
  const file = page.getByLabel('CV files');
  await expect(file).toBeEnabled();
  const { readFileSync } = await import('node:fs');
  await file.setInputFiles([
    { name: 'Readable.pdf', mimeType: 'application/pdf', buffer: readFileSync('tests/fixtures/synthetic-sql.pdf') },
    { name: 'Broken.pdf', mimeType: 'application/pdf', buffer: Buffer.from('invalid PDF') },
  ]);
  await page.getByRole('button', { name: 'Upload CVs', exact: true }).click();
  const counts = page.getByLabel('CV processing counts');
  await expect(counts).toContainText('1 awaiting criteria', { timeout: 20_000 });
  await expect(counts).toContainText('1 need a readable file');

  await page.getByRole('button', { name: 'Needs a readable file', exact: true }).click();
  const broken = page.getByRole('article').filter({ hasText: 'Broken.pdf' });
  await broken.getByText('Replace CV', { exact: true }).click();
  await broken.getByLabel('Replacement CV').setInputFiles('tests/fixtures/synthetic-sql.pdf');
  await broken.getByRole('button', { name: 'Upload replacement' }).click();
  await expect(counts).toContainText('2 awaiting criteria', { timeout: 20_000 });
  await expect(counts).toContainText('0 need a readable file');

  await page.getByRole('button', { name: 'Set criteria to start ranking' }).click();
  await expect(page.getByRole('tab', { name: 'Criteria' })).toHaveAttribute('aria-selected', 'true');
  await page.getByRole('button', { name: 'Add a criterion' }).click();
  await page.getByLabel('Criterion 1 name').fill('SQL');
  await page.getByLabel('Criterion 1 skill').fill('SQL');
  await page.getByRole('button', { name: 'Use these criteria' }).click();
  await page.getByRole('tab', { name: 'Applicants' }).click();
  await expect(counts).toContainText('2 ranked', { timeout: 20_000 });
  await page.getByRole('button', { name: 'View all applicants' }).click();
  await page.getByRole('searchbox', { name: 'Search applicants' }).fill('Readable.pdf');
  const rows = page.getByRole('list', { name: 'Applicant matches' }).locator(':scope > li');
  await expect(rows).toHaveCount(1);
  await expect(rows.first()).toContainText('100 out of 100');
});
