import { expect, test, type Page } from '@playwright/test';
import { captureWorkspace, clearSettings, createVacancy } from './ranking-helpers';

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
    if (path === '/settings') {
      const model = page.getByRole('region', { name: 'Language model' }).getByLabel('Model', { exact: true });
      await expect(model).toHaveCSS('min-height', '44px');
      await expect(model).toHaveCSS('border-top-color', 'rgb(117, 129, 147)');
    }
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

const breakpoints = [[1440, 980], [1024, 900], [768, 900], [390, 844], [320, 780]];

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
  await expect(page.getByRole('heading', { name: 'Software Engineer', exact: true })).toBeVisible();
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
  const mira = table.getByRole('button', { name: 'Mira Chen', exact: true });
  await expect(page.getByRole('status', { name: 'CV processing counts' })).toBeVisible();
  if (!(await mira.isVisible())) {
    await page.getByRole('button', { name: 'Upload CVs', exact: true }).click();
    const upload = page.getByRole('region', { name: 'CV upload' });
    await upload.getByText('Synthetic demo CVs', { exact: true }).click();
    const files = await Promise.all(['Mira Chen', 'Noah Patel', 'Elena Ruiz'].map(async (name) => {
      const filename = `${name}.pdf`;
      const url = await upload.getByRole('link', { name: filename }).getAttribute('href');
      const response = await page.request.get(url!);
      expect(response.ok()).toBeTruthy();
      return { name: filename, mimeType: 'application/pdf', buffer: await response.body() };
    }));
    await upload.getByLabel('CV files').setInputFiles(files);
    if (process.env.TALENTHIRE_SCREENSHOTS) await captureAtBreakpoints(page, 'upload-selected');
    await upload.getByRole('button', { name: 'Upload CVs', exact: true }).click();
    await page.getByRole('button', { name: 'Close upload picker' }).click();
  }
  await expect(mira).toBeVisible({ timeout: 30_000 });
  await expect(table.getByRole('button', { name: 'Noah Patel', exact: true })).toBeVisible({ timeout: 30_000 });

  await mira.click();
  const match = page.getByRole('dialog', { name: 'Mira Chen' });
  const shortlist = match.getByRole('button', { name: 'Shortlist', exact: true });
  if (await shortlist.isVisible()) {
    await shortlist.click();
    await match.getByLabel('Reason for changing the shortlist').fill('Relevant backend work.');
    await match.getByRole('button', { name: 'Confirm shortlist' }).click();
    await expect(match.getByRole('button', { name: 'Shortlisted', exact: true })).toBeVisible();
  }
  await match.getByRole('button', { name: 'Close' }).click();
  const row = table.getByRole('row').filter({ has: page.getByRole('button', { name: 'Mira Chen', exact: true }) });
  await row.getByText('Applicant actions', { exact: true }).click();
  const profile = (await row.getByRole('link', { name: 'Candidate profile' }).getAttribute('href'))!;
  await row.getByText('Applicant actions', { exact: true }).click();

  for (const [url, heading, name] of [
    ['/', 'Dashboard', 'dashboard'],
    ['/vacancies', 'Vacancies', 'vacancies'],
    ['/settings', 'AI settings', 'settings'],
    [profile, 'Mira Chen', 'candidate-profile'],
  ]) {
    await page.goto(url);
    await expect(page.getByRole('heading', { name: heading, exact: true, level: 1 })).toBeVisible();
    if (name === 'dashboard') await expect(page.getByRole('region', { name: 'Open vacancies' }).getByRole('link', { name: 'Software Engineer' })).toBeVisible();
    if (name === 'vacancies') await expect(page.getByRole('table', { name: 'Vacancy list' })).toBeVisible();
    if (name === 'settings') await expect(page.getByRole('region', { name: 'Embedding model' })).toBeVisible();
    if (name === 'candidate-profile') await expect(page.getByRole('region', { name: 'Profile review' }).getByText('Extracted CV facts')).toBeVisible();
    await captureAtBreakpoints(page, name);
  }

  await page.goto(vacancy);
  await expect(mira).toBeVisible();
  await captureAtBreakpoints(page, 'vacancy-applicants');
  await page.getByRole('button', { name: 'Upload CVs', exact: true }).click();
  await captureAtBreakpoints(page, 'vacancy-upload');
  await page.getByRole('button', { name: 'Close upload picker' }).click();

  await page.getByRole('tab', { name: 'Overview' }).click();
  await expect(page.getByRole('form', { name: 'Vacancy description' })).toBeVisible();
  await captureAtBreakpoints(page, 'vacancy-overview');
  await page.getByRole('tab', { name: 'Criteria' }).click();
  await expect(active.getByText('Python backend development', { exact: true })).toBeVisible();
  await captureAtBreakpoints(page, 'vacancy-criteria');
  await page.getByRole('tab', { name: 'Shortlist' }).click();
  await expect(page.getByRole('table', { name: 'Shortlisted applicants' }).getByRole('button', { name: 'Mira Chen', exact: true })).toBeVisible();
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
