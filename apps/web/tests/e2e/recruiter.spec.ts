import { expect, test } from '@playwright/test';
import { activateLanguageModel, addManualApplicant, addSkillCriterion, clearSettings, createVacancy } from './ranking-helpers';

test.describe('automatic recruiter ranking', () => {
  test.beforeEach(async ({ page }) => clearSettings(page));

  test('ranks the bundled demo and reviews actual PDF evidence on desktop and phone', async ({ page }) => {
    test.setTimeout(90_000);
    await page.goto('/');
    await page.getByRole('button', { name: 'Open Software Engineer demo' }).click();
    await expect(page.getByRole('heading', { name: 'Software Engineer', exact: true, level: 1 })).toBeVisible();
    await page.getByRole('tab', { name: 'Overview' }).click();
    await expect(page.getByRole('region', { name: 'Job description' })).toContainText('Alder Harbor');
    await page.getByRole('tab', { name: 'Criteria' }).click();
    await page.getByRole('button', { name: 'Use these criteria' }).click();
    await expect(page.getByRole('heading', { name: 'Active criteria · Version 1' })).toBeVisible();

    await page.getByRole('tab', { name: 'Applicants' }).click();
    await page.getByRole('button', { name: 'Upload CVs', exact: true }).click();
    const upload = page.getByRole('dialog', { name: 'Upload CVs' });
    await upload.getByText('Synthetic demo CVs', { exact: true }).click();
    const profiles = ['Mira Chen', 'Noah Patel', 'Elena Ruiz'];
    const files = await Promise.all(profiles.map(async (name) => {
      const filename = `${name}.pdf`;
      const link = await upload.getByRole('link', { name: filename }).getAttribute('href');
      const response = await page.request.get(link!);
      expect(response.ok()).toBeTruthy();
      return { name: filename, mimeType: 'application/pdf', buffer: await response.body() };
    }));
    await upload.getByLabel('CV files').setInputFiles(files);
    await upload.getByRole('button', { name: 'Upload CVs', exact: true }).click();
    await expect(upload).toHaveCount(0);
    const ranking = page.getByRole('table', { name: 'Applicant matches' });
    await expect(ranking.locator('tbody').getByRole('row')).toHaveCount(3, { timeout: 30_000 });
    await expect(ranking.getByRole('columnheader', { name: 'Match / 100' })).toBeVisible();
    await expect(ranking.locator('tbody').getByRole('row').first()).toContainText('Mira Chen');
    await expect(ranking.locator('tbody').getByRole('row').first()).toContainText('100 out of 100');
    await expect(page.getByRole('button', { name: /approve profile|evaluate selected/i })).toHaveCount(0);

    const launch = ranking.getByRole('button', { name: 'Review Mira Chen', exact: true });
    await launch.focus();
    await page.keyboard.press('Enter');
    await expect(page).toHaveURL(/tab=applicants&application=/);
    const dialog = page.getByRole('dialog', { name: 'Mira Chen' });
    await expect(dialog.getByRole('heading', { name: 'Match breakdown' })).toBeVisible();
    await expect(dialog.getByRole('heading', { name: 'Original CV' })).toBeVisible();
    const source = dialog.getByRole('button', { name: /Page 1.*reconcile stock across three warehouses/ });
    await source.click();
    await expect(dialog.getByText('Page 1 of 1')).toBeVisible({ timeout: 15_000 });
    await expect(dialog.locator('[data-cited="true"]').first()).toBeVisible();
    await expect(dialog.getByText('100 / 100', { exact: true })).toBeVisible();
    await page.keyboard.press('Escape');
    await expect(dialog).toBeHidden();
    await expect(launch).toBeFocused();

    await ranking.getByRole('checkbox', { name: 'Compare Mira Chen' }).check();
    await ranking.getByRole('checkbox', { name: 'Compare Noah Patel' }).check();
    const compare = page.getByRole('button', { name: 'Compare', exact: true });
    await compare.click();
    const comparison = page.getByRole('dialog', { name: 'Compare applicants' });
    const comparisonTable = comparison.getByRole('table', { name: 'Criterion comparison' });
    await expect(comparisonTable.getByRole('columnheader', { name: 'Mira Chen' })).toBeVisible();
    await expect(comparisonTable.getByRole('columnheader', { name: 'Noah Patel' })).toBeVisible();
    await expect(comparisonTable.getByRole('rowheader', { name: 'REST API development', exact: true })).toBeVisible();
    await expect(comparisonTable.getByRole('rowheader')).toHaveCount(4);
    await page.keyboard.press('Escape');
    await expect(compare).toBeFocused();

    // Simulate a transient version change between the two match reads.
    await page.route('**/api/v1/vacancies/*/applications/*/match', async (route) => {
      const response = await route.fetch();
      const data = await response.json();
      if (data.name === 'Noah Patel') data.criteria_version += 1;
      await route.fulfill({ response, json: data });
    });
    await compare.click();
    await expect(comparison.getByText(/Ranking results changed while loading/)).toBeVisible();
    await expect(comparisonTable).toHaveCount(0);
    await page.unroute('**/api/v1/vacancies/*/applications/*/match');
    await page.keyboard.press('Escape');

    await ranking.getByRole('checkbox', { name: 'Compare Elena Ruiz' }).check();
    await expect(page.getByText('3 of 3 selected')).toBeVisible();
    await addManualApplicant(page, 'Comparison limit candidate');
    await page.getByRole('button', { name: 'View all applicants', exact: true }).click();
    const fourth = ranking.getByRole('checkbox', { name: 'Compare Comparison limit candidate', exact: true });
    await expect(fourth).toBeDisabled();
    await page.getByRole('button', { name: 'Clear selection' }).click();
    await expect(fourth).toBeDisabled();
    await expect(ranking.getByRole('checkbox', { name: 'Compare Mira Chen' })).toBeEnabled();
    await expect(ranking.getByRole('checkbox', { name: 'Compare Mira Chen' })).not.toBeChecked();
    await page.getByRole('button', { name: 'Top matches', exact: true }).click();

    await page.setViewportSize({ width: 390, height: 844 });
    await expect(page.getByRole('button', { name: 'Review Mira Chen', exact: true })).toBeVisible();
    const miraRow = ranking.locator('tbody').getByRole('row').filter({ hasText: 'Mira Chen' });
    await miraRow.getByLabel('Applicant actions', { exact: true }).click();
    const profileLinkBox = await miraRow.getByRole('link', { name: 'Candidate profile' }).boundingBox();
    expect(profileLinkBox?.width ?? 0).toBeGreaterThan(104);
    await miraRow.getByLabel('Applicant actions', { exact: true }).click();
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
    await launch.click();
    await source.click();
    await expect(dialog.getByRole('tab', { name: 'Original CV' })).toHaveAttribute('aria-selected', 'true');
    await expect(dialog.getByRole('tabpanel', { name: 'Original CV' })).toBeFocused();
    await expect(dialog.getByText('Page 1 of 1')).toBeVisible();
    await expect(dialog.locator('[data-cited="true"]').first()).toBeVisible();
    await dialog.getByRole('tab', { name: 'Match breakdown' }).click();
    await expect(dialog.getByText('100 / 100', { exact: true })).toBeVisible();
    await dialog.getByRole('tab', { name: 'Original CV' }).click();
    await expect(dialog.getByText('Page 1 of 1')).toBeVisible();
    await expect(dialog.locator('[data-cited="true"]').first()).toBeVisible();
    await expect(dialog.getByRole('button', { name: 'Add note' })).toBeVisible();
    await expect(dialog.getByRole('button', { name: 'Shortlist', exact: true })).toBeVisible();
    expect(await dialog.evaluate((el) => el.scrollWidth)).toBeLessThanOrEqual(await dialog.evaluate((el) => el.clientWidth));
  });

  test('shows original CV evidence and retries match and history reads independently', async ({ page }) => {
    test.setTimeout(90_000);
    await activateLanguageModel(page);
    await createVacancy(page, `Original CV evidence ${Date.now()}`);
    await addSkillCriterion(page, 'SQL');
    await page.getByRole('button', { name: 'Use these criteria' }).click();
    await page.getByRole('tab', { name: 'Applicants' }).click();
    await page.getByRole('button', { name: 'Upload CVs', exact: true }).click();
    const upload = page.getByRole('dialog', { name: 'Upload CVs' });
    const docx = process.env.TALENTHIRE_TEST_DOCX === '1';
    await upload.getByLabel('CV files').setInputFiles(`tests/fixtures/synthetic-sql.${docx ? 'docx' : 'pdf'}`);
    await upload.getByRole('button', { name: 'Upload CVs', exact: true }).click();
    await expect(upload).toHaveCount(0);

    const matchPath = '**/api/v1/vacancies/*/applications/*/match';
    const historyPath = '**/api/v1/applications/*/reviews';
    await page.route(matchPath, (route) => route.fulfill({ status: 500 }));
    await page.route(historyPath, (route) => route.fulfill({ status: 500 }));
    await page.getByRole('button', { name: 'Review Synthetic Candidate', exact: true }).click({ timeout: 20_000 });
    const dialog = page.getByRole('dialog');
    await expect(dialog.getByRole('alert')).toContainText('This applicant match is unavailable.');
    await page.unroute(matchPath);
    await dialog.getByRole('button', { name: 'Retry match' }).click();
    await expect(dialog.getByRole('button', { name: 'Retry history' })).toBeVisible();
    await page.unroute(historyPath);
    await dialog.getByRole('button', { name: 'Retry history' }).click();
    await expect(dialog.getByText('No review actions yet.')).toBeVisible();
    if (docx) {
      await dialog.getByRole('button', { name: /Open CV passage.*Built SQL reports/ }).click();
      await expect(dialog.locator('mark')).toContainText('Built SQL reports.');
    } else {
      await dialog.getByRole('button', { name: /Page 1.*Built SQL reports/ }).click();
      await expect(dialog.locator('[data-cited="true"]').first()).toBeVisible();
    }
    const download = dialog.getByRole('link', { name: 'Download CV' });
    const downloadHref = (await download.getAttribute('href'))!;
    const response = await page.request.get(downloadHref);
    expect(response.ok()).toBeTruthy();
    expect(response.headers()['content-type']).toContain(docx
      ? 'application/vnd.openxmlformats-officedocument.wordprocessingml.document'
      : 'application/pdf');
    await dialog.getByRole('button', { name: 'Close' }).click();

    if (!docx) {
      // Failed PDF preview still keeps Download CV usable
      await page.route('**/api/v1/documents/*/content', (route) => route.fulfill({ status: 500 }));
      await page.getByRole('button', { name: 'Review Synthetic Candidate', exact: true }).click();
      await expect(dialog.getByText('PDF preview is unavailable. Download the CV to view the original.')).toBeVisible({ timeout: 15_000 });
      await expect(dialog.getByRole('link', { name: 'Download CV' })).toHaveAttribute('href', downloadHref);
      await page.unroute('**/api/v1/documents/*/content');
      await dialog.getByRole('button', { name: 'Close' }).click();

      // DOCX source-text fallback and <mark> citation highlight
      await page.route('**/api/v1/vacancies/*/applications/*/match', async (route) => {
        const res = await route.fetch();
        const data = await res.json();
        data.document = {
          id: data.document.id,
          filename: 'synthetic-sql.docx',
          media_type: 'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
          blocks: [{ anchor: 'docx:p2', text: 'Built SQL reports.' }],
        };
        data.criteria[0].citations = [{
          block_id: 'docx:p2',
          start: 0,
          end: 18,
          excerpt: 'Built SQL reports.',
        }];
        await route.fulfill({ response: res, json: data });
      });
      await page.getByRole('button', { name: 'Review Synthetic Candidate', exact: true }).click();
      await dialog.getByRole('button', { name: /Open CV passage.*Built SQL reports/ }).click();
      await expect(dialog.locator('mark')).toContainText('Built SQL reports.');
      await expect(dialog.getByRole('link', { name: 'Download CV' })).toHaveAttribute('href', downloadHref);
      await page.unroute('**/api/v1/vacancies/*/applications/*/match');
    }
  });

  test('automatically refreshes a corrected fact and keeps the recruiter’s review', async ({ page }) => {
    test.setTimeout(90_000);
    await activateLanguageModel(page);
    await createVacancy(page, 'Data engineer ranking', 'SQL development experience required.');
    await addSkillCriterion(page, 'SQL');
    await page.getByRole('button', { name: 'Use these criteria' }).click();
    await page.getByRole('tab', { name: 'Applicants' }).click();
    await page.getByRole('button', { name: 'Upload CVs', exact: true }).click();
    const upload = page.getByRole('dialog', { name: 'Upload CVs' });
    await upload.getByLabel('CV files').setInputFiles('tests/fixtures/synthetic-sql-two-pages.pdf');
    await upload.getByRole('button', { name: 'Upload CVs', exact: true }).click();
    await expect(upload).toHaveCount(0);
    await page.getByRole('button', { name: 'Review Synthetic Candidate', exact: true }).click({ timeout: 20_000 });
    const match = page.getByRole('dialog', { name: 'Synthetic Candidate' });
    await expect(match.getByText('100 / 100', { exact: true })).toBeVisible();
    await expect(match.getByText('Page 1 of 2')).toBeVisible({ timeout: 15_000 });
    await match.getByRole('button', { name: /Page 2.*Built SQL reports/ }).click();
    await expect(match.getByText('Page 2 of 2')).toBeVisible();
    await expect(match.locator('[data-cited="true"]').first()).toBeVisible();
    await match.getByRole('button', { name: 'Shortlist', exact: true }).click();
    const shortlistDialog = page.getByRole('dialog', { name: 'Shortlist candidate' });
    await shortlistDialog.getByLabel('Reason for changing the shortlist').fill('Relevant SQL work');
    await shortlistDialog.getByRole('button', { name: 'Confirm shortlist' }).click();
    await expect(match.getByRole('button', { name: 'Shortlisted', exact: true })).toBeVisible();
    await match.getByRole('button', { name: 'Add note' }).click();
    const noteDialog = page.getByRole('dialog', { name: 'Add reviewer note' });
    await noteDialog.getByLabel('Note', { exact: true }).fill('Ask about reporting scope');
    await noteDialog.getByRole('button', { name: 'Save note' }).click();
    await expect(match.getByText('Ask about reporting scope')).toBeVisible();

    await match.getByRole('button', { name: 'Correct extracted detail' }).click();
    const correctionDialog = page.getByRole('dialog', { name: 'Correct extracted detail' });
    await correctionDialog.getByLabel('CV detail').selectOption({ label: 'skill · SQL' });
    await correctionDialog.getByLabel('Remove this extracted detail').check();
    await correctionDialog.getByLabel('Reason for correction').fill('Treat the work detail as unverified.');
    await correctionDialog.getByRole('button', { name: 'Save correction' }).click();
    await expect(match.getByRole('heading', { name: 'Insufficient CV evidence' })).toBeVisible({ timeout: 15_000 });
    await expect(match.getByText('Ask about reporting scope')).toBeVisible();
    await match.getByRole('button', { name: 'Close' }).click();
    await page.getByRole('tab', { name: 'Shortlist' }).click();
    await expect(page.getByRole('table', { name: 'Shortlisted applicants' }).getByText('Synthetic Candidate')).toBeVisible();
    await page.getByRole('table', { name: 'Shortlisted applicants' }).getByRole('button', { name: 'Review Synthetic Candidate', exact: true }).click();
    await expect(page).toHaveURL(/tab=shortlist&application=/);
    await expect(page.getByRole('dialog', { name: 'Synthetic Candidate' }).getByText('Back to shortlist')).toBeVisible();
    await page.getByRole('dialog', { name: 'Synthetic Candidate' }).getByRole('button', { name: 'Close' }).click();
  });
});
