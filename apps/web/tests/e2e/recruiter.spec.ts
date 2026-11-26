import { expect, test } from '@playwright/test';
import { activateLanguageModel, clearSettings, createVacancy, addSkillCriterion } from './ranking-helpers';

test.describe('automatic recruiter ranking', () => {
  test.beforeEach(async ({ page }) => clearSettings(page));

  test('ranks the bundled demo and reviews actual PDF evidence on desktop and phone', async ({ page }) => {
    test.setTimeout(90_000);
    await page.goto('/');
    await page.getByRole('button', { name: 'Open Software Engineer demo' }).click();
    await expect(page.getByRole('heading', { name: 'Software Engineer', exact: true })).toBeVisible();
    await page.getByRole('tab', { name: 'Overview' }).click();
    await expect(page.getByRole('textbox', { name: 'Description' })).toHaveValue(/Alder Harbor/);
    await page.getByRole('tab', { name: 'Criteria' }).click();
    await page.getByRole('button', { name: 'Use these criteria' }).click();
    await expect(page.getByRole('heading', { name: 'Active criteria · Version 1' })).toBeVisible();

    await page.getByRole('tab', { name: 'Applicants' }).click();
    await page.getByRole('button', { name: 'Upload CVs', exact: true }).click();
    const upload = page.getByRole('region', { name: 'CV upload' });
    await page.getByText('Synthetic demo CVs', { exact: true }).click();
    const profiles = ['Mira Chen', 'Noah Patel', 'Elena Ruiz'];
    const files = await Promise.all(profiles.map(async (name) => {
      const filename = `${name}.pdf`;
      const link = await page.getByRole('link', { name: filename }).getAttribute('href');
      const response = await page.request.get(link!);
      expect(response.ok()).toBeTruthy();
      return { name: filename, mimeType: 'application/pdf', buffer: await response.body() };
    }));
    await page.getByLabel('CV files').setInputFiles(files);
    await upload.getByRole('button', { name: 'Upload CVs', exact: true }).click();
    const ranking = page.getByRole('table', { name: 'Applicant matches' });
    await expect(ranking.getByRole('columnheader', { name: 'Match score' })).toBeVisible();
    await expect(ranking.locator('tbody').getByRole('row')).toHaveCount(3, { timeout: 30_000 });
    await expect(ranking.locator('tbody').getByRole('row').first()).toContainText('Mira Chen');
    await expect(ranking.locator('tbody').getByRole('row').first()).toContainText('100 out of 100');
    await expect(page.getByRole('button', { name: /approve profile|evaluate selected/i })).toHaveCount(0);

    const launch = ranking.getByRole('button', { name: 'Mira Chen', exact: true });
    await launch.focus();
    await page.keyboard.press('Enter');
    const dialog = page.getByRole('dialog', { name: 'Mira Chen' });
    await expect(dialog.getByRole('heading', { name: 'How this score was calculated' })).toBeVisible();
    await expect(dialog.getByRole('heading', { name: 'Original CV' })).toBeVisible();
    const source = dialog.getByRole('button', { name: /Page 1.*reconcile stock across three warehouses/ });
    await source.click();
    await expect(dialog.getByText('Page 1 of 1')).toBeVisible({ timeout: 15_000 });
    await expect(dialog.locator('[data-cited="true"]').first()).toBeVisible();
    await expect(dialog.getByText('100 out of 100', { exact: true })).toBeVisible();
    await page.keyboard.press('Escape');
    await expect(dialog).toBeHidden();

    await ranking.getByRole('checkbox', { name: 'Compare Mira Chen' }).check();
    await ranking.getByRole('checkbox', { name: 'Compare Noah Patel' }).check();
    await page.getByRole('button', { name: 'Compare', exact: true }).click();
    await expect(page.getByRole('dialog', { name: 'Compare applicants' }).getByText('Noah Patel')).toBeVisible();
    await page.keyboard.press('Escape');

    await page.setViewportSize({ width: 390, height: 844 });
    await expect(page.getByRole('button', { name: 'Mira Chen', exact: true })).toBeVisible();
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
    await launch.click();
    await source.click();
    await expect(dialog.getByRole('tab', { name: 'Original CV' })).toHaveAttribute('aria-selected', 'true');
    await expect(dialog.getByText('Page 1 of 1')).toBeVisible();
    await expect(dialog.locator('[data-cited="true"]').first()).toBeVisible();
    await dialog.getByRole('tab', { name: 'Match breakdown' }).click();
    await expect(dialog.getByText('100 out of 100', { exact: true })).toBeVisible();
    await dialog.getByRole('tab', { name: 'Original CV' }).click();
    await expect(dialog.getByText('Page 1 of 1')).toBeVisible();
    await expect(dialog.locator('[data-cited="true"]').first()).toBeVisible();
    await expect(dialog.getByRole('button', { name: 'Add note' })).toBeVisible();
    await expect(dialog.getByRole('button', { name: 'Shortlist', exact: true })).toBeVisible();
    expect(await dialog.evaluate((el) => el.scrollWidth)).toBeLessThanOrEqual(await dialog.evaluate((el) => el.clientWidth));
  });

  test('automatically refreshes a corrected fact and keeps the recruiter’s review', async ({ page }) => {
    await activateLanguageModel(page);
    await createVacancy(page, 'Data engineer ranking', 'SQL development experience required.');
    await addSkillCriterion(page, 'SQL');
    await page.getByRole('button', { name: 'Use these criteria' }).click();
    await page.getByRole('tab', { name: 'Applicants' }).click();
    await page.getByRole('button', { name: 'Upload CVs', exact: true }).click();
    const upload = page.getByRole('region', { name: 'CV upload' });
    await upload.getByLabel('CV files').setInputFiles('tests/fixtures/synthetic-sql-two-pages.pdf');
    await upload.getByRole('button', { name: 'Upload CVs', exact: true }).click();
    await page.getByRole('button', { name: 'Synthetic Candidate', exact: true }).click({ timeout: 20_000 });
    const match = page.getByRole('dialog', { name: 'Synthetic Candidate' });
    await expect(match.getByText('100 out of 100', { exact: true })).toBeVisible();
    await expect(match.getByText('Page 1 of 2')).toBeVisible({ timeout: 15_000 });
    await match.getByRole('button', { name: /Page 2.*Built SQL reports/ }).click();
    await expect(match.getByText('Page 2 of 2')).toBeVisible();
    await expect(match.locator('[data-cited="true"]').first()).toBeVisible();
    await match.getByRole('button', { name: 'Shortlist', exact: true }).click();
    await match.getByLabel('Reason for changing the shortlist').fill('Relevant SQL work');
    await match.getByRole('button', { name: 'Confirm shortlist' }).click();
    await expect(match.getByRole('button', { name: 'Shortlisted', exact: true })).toBeVisible();
    await match.getByRole('button', { name: 'Add note' }).click();
    await match.getByLabel('Note', { exact: true }).fill('Ask about reporting scope');
    await match.getByRole('button', { name: 'Save note' }).click();
    await expect(match.getByText('Ask about reporting scope')).toBeVisible();

    await match.getByRole('button', { name: 'Correct extracted detail' }).click();
    await match.getByLabel('CV detail').selectOption({ label: 'skill · SQL' });
    await match.getByLabel('Remove this extracted detail').check();
    await match.getByLabel('Reason for correction').fill('Treat the work detail as unverified.');
    await match.getByRole('button', { name: 'Save correction' }).click();
    await expect(match.getByRole('heading', { name: 'Insufficient CV evidence' })).toBeVisible({ timeout: 15_000 });
    await expect(match.getByText('Ask about reporting scope')).toBeVisible();
    await match.getByRole('button', { name: 'Close' }).click();
    await page.getByRole('tab', { name: 'Shortlist' }).click();
    await expect(page.getByRole('table', { name: 'Shortlisted applicants' }).getByText('Synthetic Candidate')).toBeVisible();
  });
});
