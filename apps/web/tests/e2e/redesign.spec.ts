import { expect, test, type Page } from '@playwright/test';
import { activateLanguageModel, addSkillCriterion, captureWorkspace, clearSettings, createVacancy } from './ranking-helpers';

const expectedNav = {
  '/': 'Dashboard',
  '/vacancies': 'Vacancies',
  '/settings': 'AI settings',
} as const;

for (const path of ['/', '/vacancies', '/settings'] as const) {
  test(`workspace landmarks and keyboard entry on ${path}`, async ({ page }) => {
    await page.setViewportSize({ width: 1440, height: 980 });
    await page.goto(path);
    await expect(page.getByRole('main')).toHaveCount(1);
    const nav = page.getByRole('navigation', { name: 'Workspace' });
    const activeLink = nav.getByRole('link', { name: expectedNav[path], exact: true });
    await expect(activeLink).toHaveAttribute('aria-current', 'page');
    await expect(activeLink).toHaveCSS('background-color', 'rgb(224, 229, 237)');
    await expect(page.locator('.app-rail')).toHaveCSS('width', '218px');
    await expect(page.locator('.app-rail')).toHaveCSS('background-color', 'rgb(242, 243, 245)');
    if (path === '/') {
      await expect(page.getByRole('link', { name: 'New vacancy', exact: true })).toHaveCSS('background-color', 'rgb(52, 76, 135)');
    }
    await page.keyboard.press('Tab');
    const skip = page.getByRole('link', { name: 'Skip to content' });
    await expect(skip).toBeFocused();
    await expect(skip).toBeVisible();
    await expect(skip).toHaveCSS('outline-color', 'rgb(52, 76, 135)');
    await page.keyboard.press('Enter');
    await expect(page.getByRole('main')).toBeFocused();

    await page.setViewportSize({ width: 390, height: 844 });
    for (const label of ['Dashboard', 'Vacancies', 'AI settings']) {
      const link = nav.getByRole('link', { name: label, exact: true });
      await expect(link).toBeVisible();
      await expect(link).toHaveCSS('min-height', '44px');
    }
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);

    await page.setViewportSize({ width: 320, height: 780 });
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(320);
    if (path === '/settings') {
      const model = page.getByRole('region', { name: 'Language model' }).getByLabel('Model', { exact: true });
      await expect(model).toHaveCSS('min-height', '44px');
      await expect(model).toHaveCSS('border-top-color', 'rgb(215, 219, 224)');
      const provider = page.getByRole('region', { name: 'Language model' }).getByLabel('Provider', { exact: true });
      await provider.selectOption('ollama');
      const checkbox = page.getByRole('checkbox', { name: 'Hosted provider (data leaves this machine)' }).first();
      await expect(checkbox).toHaveCSS('border-top-color', 'rgb(174, 185, 202)');
    }
  });
}

test('vacancy creation opens on demand, searches, filters, and restores focus to the new row', async ({ page }) => {
  // Check read failure and retry state separately
  await page.route('**/api/v1/vacancies', (route) => {
    if (route.request().method() !== 'GET') return route.fallback();
    return route.fulfill({ status: 503 });
  });
  await page.goto('/vacancies');
  await expect(page.getByRole('alert').filter({ hasText: 'Vacancies could not be loaded.' })).toBeVisible();
  await page.unroute('**/api/v1/vacancies');

  // Check empty workspace state separately
  await page.route('**/api/v1/vacancies', (route) => {
    if (route.request().method() !== 'GET') return route.fallback();
    return route.fulfill({ status: 200, json: { items: [], next_cursor: null } });
  });
  await page.getByRole('button', { name: 'Retry vacancies' }).click();
  await expect(page.getByText('No vacancies yet')).toBeVisible();
  await page.unroute('**/api/v1/vacancies');
  await page.reload();

  // Open via button, preserve unsaved input across close/reopen, and restore focus to New vacancy on Cancel
  const newVacancyButton = page.getByRole('button', { name: 'New vacancy', exact: true });
  await expect(page.getByRole('dialog', { name: 'New vacancy' })).toHaveCount(0);
  await newVacancyButton.click();
  const drawer = page.getByRole('dialog', { name: 'New vacancy' });
  await expect(drawer).toBeVisible();
  await expect(drawer.getByLabel('Vacancy title')).toBeFocused();
  await drawer.getByLabel('Vacancy title').fill('Unsaved vacancy');
  await drawer.getByRole('button', { name: 'Cancel' }).click();
  await expect(drawer).toHaveCount(0);
  await expect(newVacancyButton).toBeFocused();

  await newVacancyButton.click();
  await expect(drawer.getByLabel('Vacancy title')).toHaveValue('Unsaved vacancy');
  await drawer.getByLabel('Vacancy title').fill('');
  await page.keyboard.press('Escape');
  await expect(drawer).toHaveCount(0);
  await expect(newVacancyButton).toBeFocused();

  // Open via ?create=1 and confirm dismissing clears ?create=1 so reload does not reopen
  await page.goto('/vacancies?create=1');
  await expect(drawer).toBeVisible();
  await expect(drawer.getByLabel('Vacancy title')).toBeFocused();
  await drawer.getByRole('button', { name: 'Cancel' }).click();
  await expect(drawer).toHaveCount(0);
  await expect(page).toHaveURL(/\/vacancies$/);
  await page.reload();
  await expect(drawer).toHaveCount(0);

  // Open via Dashboard New vacancy link, test error retention, then create on the real stack
  await page.getByRole('link', { name: 'Dashboard', exact: true }).click();
  await page.getByRole('link', { name: 'New vacancy', exact: true }).click();
  await expect(drawer).toBeVisible();
  await expect(drawer.getByLabel('Vacancy title')).toBeFocused();
  const form = drawer.getByRole('form', { name: 'New vacancy' });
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
  await expect(drawer).toHaveCount(0);
  await expect(page).toHaveURL(/\/vacancies$/);
  const table = page.getByRole('table', { name: 'Vacancy list' });
  await expect(table).toBeVisible();
  const link = table.getByRole('link', { name: title, exact: true });
  await expect(link).toBeVisible();
  await expect(link).toBeFocused();

  // Search and status filter + creating while incompatible search & Closed filter are active
  const searchBox = page.getByRole('searchbox', { name: 'Search vacancies' });
  await searchBox.fill('no-such-vacancy-xyz');
  await expect(page.getByText('No matching vacancies')).toBeVisible();
  await page.getByRole('button', { name: /^Closed/ }).click();
  await expect(page.getByRole('button', { name: /^Closed/ })).toHaveAttribute('aria-pressed', 'true');

  const secondTitle = `Redesign filtered ${Date.now()}`;
  await newVacancyButton.click();
  await drawer.getByLabel('Vacancy title').fill(secondTitle);
  await drawer.getByRole('button', { name: 'Create vacancy' }).click();
  await expect(drawer).toHaveCount(0);
  await expect(searchBox).toHaveValue('');
  await expect(page.getByRole('button', { name: /^All/ })).toHaveAttribute('aria-pressed', 'true');
  const secondLink = table.getByRole('link', { name: secondTitle, exact: true });
  await expect(secondLink).toBeVisible();
  await expect(secondLink).toBeFocused();

  // Reopening and dismissing via Escape after a creation still restores focus to New vacancy,
  // and icon-only close button meets 44px mobile touch targets and exposes a tooltip.
  await page.setViewportSize({ width: 390, height: 844 });
  await newVacancyButton.click();
  const closeDrawer = drawer.getByRole('button', { name: 'Close new vacancy drawer' });
  await expect(closeDrawer).toHaveAttribute('title', 'Close new vacancy drawer');
  const box = await closeDrawer.boundingBox();
  expect(box?.width ?? 0).toBeGreaterThanOrEqual(44);
  expect(box?.height ?? 0).toBeGreaterThanOrEqual(44);
  await page.keyboard.press('Escape');
  await expect(drawer).toHaveCount(0);
  await expect(newVacancyButton).toBeFocused();
});

test('vacancy editing keeps overview and criteria in their own regions', async ({ page }) => {
  await createVacancy(page, `Vacancy setup ${Date.now()}`, 'Original description');
  await page.getByRole('tab', { name: 'Applicants' }).click();
  await expect(page.getByRole('button', { name: 'Upload CVs', exact: true })).toBeVisible();
  await expect(page.getByRole('button', { name: 'Add a candidate manually', exact: true })).toBeVisible();
  await expect(page.getByRole('dialog', { name: 'Upload CVs' })).toHaveCount(0);
  await expect(page.getByRole('region', { name: 'Manual candidate intake' })).toBeHidden();
  await page.getByRole('tab', { name: 'Overview' }).click();
  const edit = page.getByRole('button', { name: 'Edit vacancy', exact: true });
  await expect(page.getByRole('region', { name: 'Applicant progress' })).toBeVisible();
  await edit.click();
  const form = page.getByRole('form', { name: 'Vacancy description' });
  await expect(form).toBeVisible();
  await form.getByLabel('Description', { exact: true }).fill('Revised description');
  await page.keyboard.press('Escape');
  await expect(edit).toBeFocused();
  await page.getByRole('tab', { name: 'Criteria' }).click();
  await expect(page.getByRole('button', { name: 'Suggest criteria', exact: true })).toBeVisible();
  await expect(page.getByRole('region', { name: 'Active criteria' })).toContainText('No active criteria');
  await page.getByRole('tab', { name: 'Overview' }).click();
  await edit.click();
  await expect(form.getByLabel('Description', { exact: true })).toHaveValue('Revised description');
  await form.getByRole('button', { name: 'Save description' }).click();
  await expect(form.getByText('Vacancy saved.')).toBeVisible();
  await form.getByRole('button', { name: 'Close vacancy' }).click();
  await page.getByRole('dialog', { name: 'Close vacancy?' }).getByRole('button', { name: 'Confirm close vacancy' }).click();
  await expect(page.getByText('Vacancy closed.')).toBeVisible();
  await expect(page.getByRole('dialog', { name: 'Edit vacancy' })).toHaveCount(0);
  await edit.click();
  await form.getByRole('button', { name: 'Reopen vacancy' }).click();
  await expect(form.getByText('Vacancy reopened.')).toBeVisible();
});

const breakpoints = [[1440, 980], [1024, 900], [768, 900], [720, 490], [390, 844], [320, 780]];

async function captureAtBreakpoints(page: Page, name: string) {
  for (const [width, height] of breakpoints) {
    await page.setViewportSize({ width, height });
    await captureWorkspace(page, name, width);
  }
}

test('reflows the workspace and evidence at the approved breakpoints', async ({ page }) => {
  test.setTimeout(240_000);
  await clearSettings(page);
  await page.goto('/');
  await page.getByRole('button', { name: 'Open Software Engineer demo' }).click();
  await expect(page.getByRole('heading', { name: 'Software Engineer', exact: true, level: 1 })).toBeVisible({ timeout: 15_000 });
  const vacancy = new URL(page.url()).pathname;

  await page.getByRole('tab', { name: 'Criteria' }).click();
  const active = page.getByRole('region', { name: /^Active criteria/ });
  await expect(active).toBeVisible();
  if (!(await active.getByText('Python backend development', { exact: true }).isVisible())) {
    await page.getByRole('button', { name: 'Use these criteria' }).click();
    await expect(active.getByText('Python backend development', { exact: true })).toBeVisible();
  }

  await page.getByRole('tab', { name: 'Applicants' }).click();
  const table = page.getByRole('table', { name: 'Applicant matches' });
  const mira = table.getByRole('button', { name: 'Review Mira Chen', exact: true });
  await expect(page.getByRole('status', { name: 'CV processing counts' })).toBeVisible();

  // Existing CVs can be absent from Top matches while AI settings are being reapplied.
  const demoFilenames = ['Mira Chen.pdf', 'Noah Patel.pdf', 'Elena Ruiz.pdf'];
  const attached = await Promise.all(demoFilenames.map(async (filename) => {
    const response = await page.request.get(`/api/v1${vacancy}/ranking`, {
      params: { mode: 'all', search: filename },
    });
    await expect(response).toBeOK();
    const { applicants }: { applicants: { filename: string | null }[] } = await response.json();
    return applicants.some((applicant) => applicant.filename === filename);
  }));
  const missingFilenames = demoFilenames.filter((_, index) => !attached[index]);

  if (missingFilenames.length) {
    await page.getByRole('button', { name: 'Upload CVs', exact: true }).click();
    const upload = page.getByRole('dialog', { name: 'Upload CVs' });
    await upload.getByText('Synthetic demo CVs', { exact: true }).click();
    const files = await Promise.all(missingFilenames.map(async (filename) => {
      const url = await upload.getByRole('link', { name: filename }).getAttribute('href');
      const response = await page.request.get(url!);
      expect(response.ok()).toBeTruthy();
      return { name: filename, mimeType: 'application/pdf', buffer: await response.body() };
    }));
    await upload.getByLabel('CV files').setInputFiles(files);
    if (process.env.TALENTHIRE_SCREENSHOTS) await captureAtBreakpoints(page, 'upload-selected');
    await upload.getByRole('button', { name: 'Upload CVs', exact: true }).click();
    await expect(upload).toHaveCount(0);
  }
  await expect(mira).toBeVisible({ timeout: 30_000 });
  await expect(table.getByRole('button', { name: 'Review Noah Patel', exact: true })).toBeVisible({ timeout: 30_000 });
  await expect(table.getByRole('link', { name: 'Mira Chen', exact: true })).toBeVisible();
  await expect(table.getByRole('columnheader', { name: 'Criteria met' })).toBeVisible();
  await expect(table.locator('tbody tr').first()).toContainText('3 / 3');

  // Manual intake filters out already-attached candidates and Needs a CV segment shows Add CV
  await page.getByRole('button', { name: 'Add a candidate manually', exact: true }).click();
  const intake = page.getByRole('dialog', { name: 'Add a candidate manually' });
  await expect(intake.getByRole('option', { name: 'Mira Chen', exact: true })).toHaveCount(0);
  await intake.getByLabel('New candidate name').fill('Jordan Blake');
  await intake.getByRole('button', { name: 'Create and attach' }).click();
  await expect(intake.getByText('Candidate created and attached to this vacancy.')).toBeVisible();
  await intake.getByRole('button', { name: 'Close', exact: true }).click();
  await page.getByRole('button', { name: 'Needs a CV', exact: true }).click();
  const jordanRow = table.getByRole('row').filter({ hasText: 'Jordan Blake' });
  await expect(jordanRow.getByRole('button', { name: 'Add CV for Jordan Blake' })).toBeVisible();
  await page.getByRole('button', { name: 'Top matches', exact: true }).click();

  // Unshortlisted Match Review shows Ready for review, pre-selects first criterion, and humanizes details
  await table.getByRole('button', { name: 'Review Noah Patel', exact: true }).click();
  const noahMatch = page.getByRole('dialog', { name: 'Noah Patel' });
  await expect(noahMatch.getByText('Ready for review', { exact: true })).toBeVisible();
  await expect(noahMatch.locator('.match-evidence-item[data-selected="true"]')).toHaveCount(1);
  await noahMatch.getByText('Evaluation details', { exact: true }).first().click();
  await expect(noahMatch.getByText('rules_v5')).toHaveCount(0);
  await noahMatch.getByRole('button', { name: 'Close' }).click();

  await mira.click();
  await expect(page).toHaveURL(/tab=applicants&application=/);
  const match = page.getByRole('dialog', { name: 'Mira Chen' });
  await expect(match.getByRole('heading', { name: 'Match breakdown' })).toBeVisible();
  const shortlist = match.getByRole('button', { name: 'Shortlist', exact: true });
  if (await shortlist.isVisible()) {
    await shortlist.click();
    const shortlistDialog = page.getByRole('dialog', { name: 'Shortlist candidate' });
    await shortlistDialog.getByLabel('Reason for changing the shortlist').fill('Relevant backend work.');
    await shortlistDialog.getByRole('button', { name: 'Confirm shortlist' }).click();
    await expect(match.getByRole('button', { name: 'Shortlisted', exact: true })).toBeVisible();
  }
  await match.getByRole('button', { name: 'Close' }).click();
  const row = table.getByRole('row').filter({ has: page.getByRole('link', { name: 'Mira Chen', exact: true }) });
  const rowHeightBefore = (await row.boundingBox())?.height ?? 0;
  await row.getByLabel('Applicant actions', { exact: true }).click();
  const rowHeightAfter = (await row.boundingBox())?.height ?? 0;
  expect(rowHeightAfter).toBeLessThanOrEqual(rowHeightBefore + 4);
  const profile = (await row.getByRole('link', { name: 'Candidate profile' }).getAttribute('href'))!;
  await row.getByLabel('Applicant actions', { exact: true }).click();

  for (const [url, heading, name] of [
    ['/', 'Dashboard', 'dashboard'],
    ['/vacancies', 'Vacancies', 'vacancies'],
    ['/settings', 'AI settings', 'settings'],
    [profile, 'Mira Chen', 'candidate-profile'],
  ]) {
    await page.goto(url);
    await expect(page.getByRole('heading', { name: heading, exact: true, level: 1 })).toBeVisible();
    if (name === 'dashboard') {
      await expect(page.getByRole('region', { name: 'Workspace metrics' })).toBeVisible();
      await expect(page.getByRole('region', { name: 'Needs attention' })).toBeVisible();
      await expect(page.getByRole('region', { name: 'Ready for review' })).toBeVisible();
      await expect(page.getByRole('region', { name: 'Recent activity' })).toBeVisible();
    }
    if (name === 'vacancies') await expect(page.getByRole('table', { name: 'Vacancy list' })).toBeVisible();
    if (name === 'settings') {
      await expect(page.getByRole('region', { name: 'Embedding model' })).toBeVisible();
      await page.evaluate(() => window.scrollTo(0, document.body.scrollHeight));
      await expect(page.getByRole('navigation', { name: 'Settings sections' }).getByRole('link', { name: 'System health' })).toHaveAttribute('aria-current', 'location');
      await page.evaluate(() => window.scrollTo(0, 0));
    }
    if (name === 'candidate-profile') {
      await expect(page.getByRole('region', { name: 'Profile review' }).getByText('Extracted CV facts')).toBeVisible();
      await expect(page.getByRole('region', { name: 'Linked vacancies', exact: true })).toContainText('Shortlisted');
    }
    await captureAtBreakpoints(page, name);
  }

  await page.goto(`${vacancy}?tab=applicants`);
  await expect(mira).toBeVisible();
  await captureAtBreakpoints(page, 'vacancy-applicants');
  await page.getByRole('button', { name: 'Upload CVs', exact: true }).click();
  await expect(page.getByRole('dialog', { name: 'Upload CVs' })).toBeVisible();
  await captureAtBreakpoints(page, 'vacancy-upload');
  await page.getByRole('dialog', { name: 'Upload CVs' }).getByRole('button', { name: 'Cancel' }).click();

  await page.getByRole('tab', { name: 'Overview' }).click();
  await expect(page.getByRole('region', { name: 'Job description' })).toBeVisible();
  await captureAtBreakpoints(page, 'vacancy-overview');
  await page.getByRole('tab', { name: 'Criteria' }).click();
  await expect(active.getByText('Python backend development', { exact: true })).toBeVisible();
  await expect(page.getByText(/Draft weight total 100 \/ 100/)).toBeVisible();
  await captureAtBreakpoints(page, 'vacancy-criteria');
  await page.getByRole('tab', { name: 'Shortlist' }).click();
  await expect(page.getByRole('table', { name: 'Shortlisted applicants' }).getByRole('button', { name: 'Review Mira Chen', exact: true })).toBeVisible();
  await captureAtBreakpoints(page, 'vacancy-shortlist');
  await page.getByRole('tab', { name: 'Applicants' }).click();

  const citation = match.getByRole('button', { name: /Page 1.*reconcile stock across three warehouses/ });
  for (const [width, height] of breakpoints) {
    await page.setViewportSize({ width, height });
    await mira.click();
    await expect(match.getByRole('heading', { name: 'Match breakdown' })).toBeVisible();
    if (width < 1024) await captureWorkspace(page, 'match-breakdown', width);
    await citation.click();
    await expect(match.locator('[data-cited="true"]').first()).toBeVisible({ timeout: 15_000 });
    await captureWorkspace(page, width < 1024 ? 'match-original-cv' : 'match-split', width);
    await match.getByRole('button', { name: 'Close' }).click();
    await expect(mira).toBeFocused();
  }

  await table.getByRole('checkbox', { name: 'Compare Mira Chen' }).check();
  await table.getByRole('checkbox', { name: 'Compare Noah Patel' }).check();
  await page.getByRole('button', { name: 'Compare', exact: true }).click();
  const comparison = page.getByRole('dialog', { name: 'Compare applicants' });
  await expect(comparison.getByRole('rowheader', { name: 'REST API development' })).toBeVisible();
  await captureAtBreakpoints(page, 'criterion-comparison');
  const criterion = comparison.getByRole('rowheader', { name: 'REST API development' });
  const fillsRow = await criterion.evaluate((cell) => cell.clientWidth >= cell.parentElement!.clientWidth * 0.8);
  expect(fillsRow).toBe(true);
  await comparison.getByRole('button', { name: 'Close' }).click();
});

test('supports compact criteria validation, strategy guide, and vacancy deep links', async ({ page }) => {
  test.setTimeout(60_000);
  await clearSettings(page);
  await createVacancy(page, `Deep link role ${Date.now()}`, 'Experience with SQL required.');
  const vacancyPath = new URL(page.url()).pathname;

  // Compact criteria setup, all-optional priority focus, invalid-years modal validation focus, and Strategy guide
  await page.getByRole('tab', { name: 'Criteria' }).click();
  await page.getByRole('button', { name: 'Add a criterion' }).click();
  const criterionDialog = page.getByRole('dialog', { name: 'Add criterion' });
  await criterionDialog.getByLabel('Criterion 1 name').fill('Total experience');
  await criterionDialog.getByLabel('Criterion 1 priority').selectOption('optional');
  await criterionDialog.getByRole('button', { name: 'Done' }).click();
  const saveDraft = page.getByRole('button', { name: 'Save criteria draft' });
  await saveDraft.click();
  const editCriterionDialog = page.getByRole('dialog', { name: 'Edit criterion' });
  await expect(editCriterionDialog.getByLabel('Criterion 1 priority')).toBeFocused();
  await expect(editCriterionDialog.getByLabel('Criterion 1 priority')).toHaveAttribute('aria-invalid', 'true');
  await editCriterionDialog.getByLabel('Criterion 1 priority').selectOption('mandatory');
  await editCriterionDialog.getByLabel('Weight').fill('100');

  await editCriterionDialog.getByLabel('Criterion 1 strategy').selectOption('experience_duration');
  await editCriterionDialog.getByLabel('Criterion 1 years (optional)').fill('2.3');
  await editCriterionDialog.getByRole('button', { name: 'Done' }).click();

  await expect(saveDraft).toBeEnabled();
  await saveDraft.click();
  await expect(editCriterionDialog.getByLabel('Criterion 1 years (optional)')).toBeFocused();
  await expect(editCriterionDialog.getByLabel('Criterion 1 years (optional)')).toHaveAttribute('aria-invalid', 'true');

  await editCriterionDialog.getByLabel('Criterion 1 years (optional)').fill('2');
  await editCriterionDialog.getByLabel('Experience scope (optional)').fill('Backend engineering');
  await editCriterionDialog.getByRole('button', { name: 'Done' }).click();
  await saveDraft.click();
  await expect(page.getByText('Criteria draft saved.')).toBeVisible();

  await page.reload();
  await page.getByRole('tab', { name: 'Criteria' }).click();
  await expect(page.getByText('Total experience')).toBeVisible();
  await expect(page.getByLabel('Criterion 1 name')).toHaveCount(0);
  await page.getByRole('button', { name: 'Edit Total experience' }).click();
  await expect(page.getByLabel('Criterion 1 minimum months')).toHaveValue('24');
  await expect(editCriterionDialog.getByLabel('Experience scope (optional)')).toHaveValue('Backend engineering');
  await expect(editCriterionDialog.getByRole('checkbox', { name: 'Full-time' })).not.toBeChecked();
  await page.getByRole('dialog', { name: 'Edit criterion' }).getByRole('button', { name: 'Done' }).click();

  await page.getByRole('button', { name: 'Strategy guide' }).click();
  const guide = page.getByRole('dialog', { name: 'Strategy guide' });
  await expect(guide.getByRole('listitem')).toHaveCount(3);
  for (const label of ['Skill check', 'AI requirement check', 'Work experience duration']) {
    await expect(guide.getByText(label, { exact: true })).toBeVisible();
  }
  await guide.getByRole('button', { name: 'Done' }).click();

  // Direct links + browser Back + off-page & unavailable match dismissal
  const appIds: string[] = [];
  for (let i = 1; i <= 21; i += 1) {
    const resp = await page.request.post(`/api/v1${vacancyPath}/applications/new-candidate`, {
      data: { display_name: `Deep Link Candidate ${String(i).padStart(2, '0')}` },
    });
    expect(resp.ok()).toBeTruthy();
    const body = (await resp.json()) as { id: string };
    appIds.push(body.id);
  }

  await page.goto('/vacancies');
  await page.goto(`${vacancyPath}?tab=criteria`);
  await expect(page.getByRole('tab', { name: 'Criteria' })).toHaveAttribute('aria-selected', 'true');
  await page.goBack();
  await expect(page).toHaveURL(/\/vacancies$/);

  await page.goto(`${vacancyPath}?tab=applicants&filter=needs_file`);
  await expect(page.getByRole('button', { name: 'Needs a readable file', exact: true })).toHaveAttribute('aria-pressed', 'true');
  // Switching away to Overview clears the URL filter; returning to Applicants resets mode out of needs_file
  await page.getByRole('tab', { name: 'Overview' }).click();
  await page.getByRole('tab', { name: 'Applicants' }).click();
  await expect(page.getByRole('button', { name: 'Top matches', exact: true })).toHaveAttribute('aria-pressed', 'true');

  // Off-page candidate match (21st applicant, while page 1 shows 20 in top/all mode)
  await page.goto(`${vacancyPath}?tab=applicants&application=${appIds[20]}`);
  const offPageDialog = page.getByRole('dialog', { name: 'Deep Link Candidate 21' });
  await expect(offPageDialog).toBeVisible();
  await offPageDialog.getByRole('button', { name: 'Close' }).click();
  await expect(offPageDialog).toHaveCount(0);
  await expect(page).toHaveURL(new RegExp(`${vacancyPath}\\?tab=applicants$`));
  await expect(page.getByRole('heading', { name: 'Applicants', level: 2 })).toBeFocused();

  // Unavailable match link: must not call /applications/{id}/reviews
  const reviewRequests: string[] = [];
  await page.route('**/api/v1/applications/*/reviews', (route) => {
    reviewRequests.push(route.request().url());
    return route.continue();
  });
  const missingUuid = '00000000-0000-4000-8000-000000000000';
  await page.goto(`${vacancyPath}?tab=applicants&application=${missingUuid}`);
  const missingDialog = page.getByRole('dialog', { name: 'Applicant match' });
  await expect(missingDialog.getByText('This applicant match is unavailable.')).toBeVisible();
  expect(reviewRequests).toEqual([]);
  await missingDialog.getByRole('button', { name: 'Close' }).click();
  await expect(missingDialog).toHaveCount(0);
  await expect(page).toHaveURL(new RegExp(`${vacancyPath}\\?tab=applicants$`));
  await expect(page.getByRole('heading', { name: 'Applicants', level: 2 })).toBeFocused();
  await page.unroute('**/api/v1/applications/*/reviews');
});

test('projects real dashboard attention, review links, and partial read states', async ({ page }) => {
  test.setTimeout(120_000);
  await clearSettings(page);

  // 0. Initial /vacancies failure notice and retry recovery
  await page.route('**/api/v1/vacancies*', (route) => {
    if (route.request().method() !== 'GET') return route.fallback();
    return route.fulfill({ status: 503 });
  });
  await page.goto('/');
  await expect(page.getByRole('alert').filter({ hasText: 'Dashboard data could not be loaded.' })).toBeVisible();
  await page.unroute('**/api/v1/vacancies*');
  await page.getByRole('button', { name: 'Retry dashboard' }).click();
  await expect(page.getByRole('region', { name: 'Workspace metrics' })).toBeVisible();

  // 1. Vacancy without criteria -> Criteria not configured in Needs attention
  const unconfiguredTitle = `Dashboard Criteria Role ${Date.now()}`;
  await createVacancy(page, unconfiguredTitle, 'Role waiting for criteria.');

  // 2. Populated vacancy with active criteria, ranked match, and unreadable file
  await activateLanguageModel(page);
  const activeTitle = `Dashboard Active Role ${Date.now()}`;
  await createVacancy(page, activeTitle, 'SQL experience required.');
  const activeVacancyPath = new URL(page.url()).pathname;

  await addSkillCriterion(page, 'SQL');
  await page.getByRole('button', { name: 'Use these criteria' }).click();
  await expect(page.getByRole('heading', { name: 'Active criteria · Version 1' })).toBeVisible();

  await page.getByRole('tab', { name: 'Applicants' }).click();
  await page.getByRole('button', { name: 'Upload CVs', exact: true }).click();
  const upload = page.getByRole('dialog', { name: 'Upload CVs' });
  const { readFileSync } = await import('node:fs');
  await upload.getByLabel('CV files').setInputFiles([
    { name: 'Synthetic.pdf', mimeType: 'application/pdf', buffer: readFileSync('tests/fixtures/synthetic-sql.pdf') },
    { name: 'Corrupt.pdf', mimeType: 'application/pdf', buffer: Buffer.from('not a pdf') },
  ]);
  await upload.getByRole('button', { name: 'Upload CVs', exact: true }).click();
  await expect(upload.getByText('1 uploaded · 1 not allowed in demo mode')).toBeVisible();
  await upload.getByRole('button', { name: 'Close upload dialog' }).click();

  await expect(page.getByRole('table', { name: 'Applicant matches' }).getByRole('button', { name: 'Review Synthetic Candidate', exact: true })).toBeVisible({ timeout: 30_000 });
  await expect(page.getByRole('status', { name: 'CV processing counts' })).toContainText('1 ranked', { timeout: 30_000 });
  await expect(page.getByRole('status', { name: 'CV processing counts' })).toContainText('1 need a readable file');

  // Verify Dashboard renders Needs attention, Ready for review, Recent activity
  await page.goto('/');
  const attention = page.getByRole('region', { name: 'Needs attention' });
  const review = page.getByRole('region', { name: 'Ready for review' });
  const activity = page.getByRole('region', { name: 'Recent activity' });
  await expect(attention).toContainText(unconfiguredTitle);
  await expect(attention).toContainText('Criteria not configured');
  await expect(attention).toContainText('CVs need attention (1)');
  await expect(review).toContainText('Synthetic Candidate');
  await expect(activity).toContainText(activeTitle);

  // Direct Criteria link + browser Back
  await attention.getByRole('link', { name: new RegExp(`Criteria not configured.*${unconfiguredTitle}`) }).click();
  await expect(page.getByRole('tab', { name: 'Criteria' })).toHaveAttribute('aria-selected', 'true');
  await page.goBack();
  await expect(page).toHaveURL(/\/$/);

  // Direct Needs-file recovery link + browser Back
  await attention.getByRole('link', { name: new RegExp(`CVs need attention.*${activeTitle}`) }).click();
  await expect(page).toHaveURL(new RegExp(`${activeVacancyPath}\\?tab=applicants&filter=needs_file`));
  await expect(page.getByRole('button', { name: 'Needs a readable file', exact: true })).toHaveAttribute('aria-pressed', 'true');
  await page.goBack();
  await expect(page).toHaveURL(/\/$/);

  // Direct Ready-for-review candidate match link + browser Back
  await review.getByRole('link', { name: new RegExp(`Synthetic Candidate.*${activeTitle}`) }).click();
  const dialog = page.getByRole('dialog', { name: 'Synthetic Candidate' });
  await expect(dialog).toBeVisible();
  await page.goBack();
  await expect(page).toHaveURL(/\/$/);
  await expect(page.getByRole('heading', { name: 'Dashboard', level: 1 })).toBeVisible();

  // Partial ranking read failure leaves known rows visible and marks incomplete data
  await page.route('**/api/v1/vacancies/*/ranking?mode=shortlist*', (route) => route.fulfill({ status: 503 }));
  await page.getByRole('button', { name: 'Refresh' }).click();
  await expect(page.getByText('Some ranking metrics are unavailable right now.')).toBeVisible();
  await expect(page.getByRole('region', { name: 'Workspace metrics' })).toContainText('Unavailable');
  await expect(review).toContainText('Synthetic Candidate');
  await page.unroute('**/api/v1/vacancies/*/ranking?mode=shortlist*');

  // Background vacancy reload failure keeps loaded content and displays reload banner
  await page.route('**/api/v1/vacancies*', (route) => {
    if (route.request().method() !== 'GET') return route.fallback();
    return route.fulfill({ status: 503 });
  });
  await page.getByRole('button', { name: 'Refresh' }).click();
  await expect(page.getByRole('alert').filter({ hasText: 'Vacancy data could not be refreshed. Showing last loaded results.' })).toBeVisible();
  await expect(review).toContainText('Synthetic Candidate');
  await page.unroute('**/api/v1/vacancies*');
});

test('verifies 200% zoom, long-title wrapping at 320px, tab arrow keys, and icon button names', async ({ page }) => {
  await clearSettings(page);
  const longTitle = 'SeniorDistributedSystemsAndObservabilityPlatformArchitectForMultiRegionEnterpriseWorkloads2026';
  await createVacancy(page, longTitle, 'Long title wrapping verification.');

  // Verify keyboard arrow navigation across vacancy tabs
  const overviewTab = page.getByRole('tab', { name: 'Overview' });
  const criteriaTab = page.getByRole('tab', { name: 'Criteria' });
  const applicantsTab = page.getByRole('tab', { name: 'Applicants' });
  await applicantsTab.focus();
  await page.keyboard.press('Home');
  await expect(overviewTab).toBeFocused();
  await page.keyboard.press('ArrowRight');
  await expect(criteriaTab).toBeFocused();

  // Check every visible button has a non-empty accessible name
  const unnamedButtons = await page.evaluate(() => {
    const buttons = Array.from(document.querySelectorAll('button'));
    return buttons
      .filter((btn) => btn.offsetParent !== null)
      .filter((btn) => {
        const text = (btn.textContent ?? '').trim();
        const aria = (btn.getAttribute('aria-label') ?? '').trim();
        const labelledBy = btn.getAttribute('aria-labelledby');
        return !text && !aria && !labelledBy;
      })
      .map((btn) => btn.outerHTML.slice(0, 120));
  });
  expect(unnamedButtons).toEqual([]);

  // Check 320px and 200% zoom (720x490) across routes with the long title present
  const routes = ['/', '/vacancies', new URL(page.url()).pathname, '/settings'];
  for (const route of routes) {
    await page.goto(route);
    for (const [width, height] of [[720, 490], [320, 780]] as const) {
      await page.setViewportSize({ width, height });
      expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width);
    }
  }
});
