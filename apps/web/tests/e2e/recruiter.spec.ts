import { expect, test, type Page } from '@playwright/test';

/** Helper to clear AI settings through the real API. */
async function clearSettings(page: Page) {
  const response = await page.request.get('/api/v1/settings');
  if (response.ok()) {
    const body = (await response.json()) as { llm: { revision: number }; embedding: { revision: number } };
    for (const capability of ['llm', 'embedding'] as const) {
      if (body[capability]?.revision !== undefined) {
        await page.request.delete(`/api/v1/settings/${capability}`, {
          data: { expected_revision: body[capability].revision },
          headers: { 'content-type': 'application/json' },
        });
      }
    }
  }
}

/** Helper to ensure synthetic demo providers are configured. */
async function ensureDemoConfigured(page: Page) {
  const response = await page.request.get('/api/v1/settings');
  expect(response.ok()).toBeTruthy();
  const body = (await response.json()) as {
    llm: { ready: boolean; revision: number };
    embedding: { ready: boolean; revision: number };
  };

  if (!body.llm.ready) {
    await page.goto('/settings');
    const llm = page.getByRole('form', { name: 'Language model settings' });
    await llm.locator('#llm-provider').selectOption('mock');
    await llm.locator('#llm-model').fill('synthetic-v1');
    await llm.locator('#llm-hosted').uncheck();
    await llm.getByRole('button', { name: 'Save and activate' }).click();
    await expect(llm.getByText('Settings saved and active.')).toBeVisible();
  }

  if (!body.embedding.ready) {
    await page.goto('/settings');
    const embedding = page.getByRole('form', { name: 'Embedding model settings' });
    await embedding.locator('#embedding-provider').selectOption('mock');
    await embedding.locator('#embedding-model').fill('synthetic-v1');
    await embedding.locator('#embedding-hosted').uncheck();
    await embedding.getByRole('button', { name: 'Save and activate' }).click();
    await expect(embedding.getByText('Settings saved and active.')).toBeVisible();
  }
}

test.describe('recruiter deterministic workflow', () => {
  test('opens the bundled Software Engineer demo and evaluates source-backed claims', async ({ page }) => {
    test.setTimeout(90_000);
    await clearSettings(page);
    await page.goto('/');
    await page.getByRole('button', { name: 'Open Software Engineer demo' }).click();
    await expect(page.getByRole('heading', { name: 'Software Engineer', exact: true })).toBeVisible();
    const workspaceUrl = page.url();
    await expect(page.getByRole('textbox', { name: 'Description' })).toHaveValue(/Alder Harbor/);
    await page.getByRole('button', { name: 'Approve criteria' }).click();
    await expect(page.getByRole('table', { name: 'Approved criteria' }).getByRole('row')).toHaveCount(4);

    const profiles = [
      { name: 'Mira Chen', excerpt: 'I built Python services that reconcile stock across three warehouses.' },
      { name: 'Noah Patel', excerpt: 'Skills: automated testing.' },
      { name: 'Elena Ruiz', excerpt: 'Our team delivered REST APIs for shipping quotes; my contribution is unspecified.' },
    ];
    const files = [];
    for (const { name } of profiles) {
      const filename = `${name}.pdf`;
      const link = page.getByRole('link', { name: filename, exact: true });
      await expect(link).toBeVisible();
      const download = page.waitForEvent('download');
      await link.click();
      const cv = await download;
      expect(cv.suggestedFilename()).toBe(filename);
      const response = await page.request.get(cv.url());
      expect(response.ok()).toBeTruthy();
      files.push({ name: filename, mimeType: 'application/pdf', buffer: await response.body() });
    }
    await page.getByLabel('CV files').setInputFiles(files);
    await page.getByRole('button', { name: 'Upload CVs' }).click();
    await expect(page.getByText('Extract: succeeded')).toHaveCount(3, { timeout: 30_000 });

    const profileUrls = await Promise.all(profiles.map(({ name }) =>
      page.getByRole('list', { name: 'Upload receipts list' })
        .getByRole('listitem').filter({ hasText: `${name}.pdf` })
        .getByRole('link', { name: 'Review profile' }).getAttribute('href')
    ));
    for (const [index, profile] of profiles.entries()) {
      const profileUrl = profileUrls[index];
      expect(profileUrl).toBeTruthy();
      await page.goto(profileUrl!);
      await expect(page.getByText(`“${profile.excerpt}”`, { exact: true })).toBeVisible();
      for (const skill of ['Python', 'Automated testing', 'REST APIs']) {
        await page.getByLabel(`Confirm ${skill} claim`, { exact: true }).check();
      }
      await page.locator('#correction-reason').fill('Verified against the synthetic CV excerpts.');
      await page.getByTestId('submit-correction-button').click();
      await expect(page.getByText('Corrected draft profile created.')).toBeVisible();
      await page.getByRole('button', { name: 'Approve profile' }).click();
      await expect(page.getByText('Profile approved and made immutable.')).toBeVisible();
    }

    // Newer rows occupy the first API pages while the three evaluated profiles stay comparable.
    const vacancyId = new URL(workspaceUrl).pathname.split('/').at(-1);
    for (let index = 1; index <= 20; index++) {
      const vacancy = await page.request.post('/api/v1/vacancies', {
        data: { title: `Pagination vacancy ${index}` },
      });
      expect(vacancy.ok()).toBeTruthy();
      const candidate = await page.request.post('/api/v1/candidates', {
        data: { display_name: `Pagination candidate ${index}` },
      });
      expect(candidate.ok()).toBeTruthy();
      const attached = await page.request.post(`/api/v1/vacancies/${vacancyId}/applications`, {
        data: { candidate_id: (await candidate.json()).id },
      });
      expect(attached.ok()).toBeTruthy();
    }

    await page.goto('/vacancies');
    await page.getByRole('link', { name: 'Software Engineer', exact: true }).click();
    await expect(page.getByLabel('Candidate', { exact: true }).locator('option').filter({ hasText: 'Mira Chen' })).toHaveCount(1);
    await expect(page.getByRole('list', { name: 'Attached candidates' }).getByRole('listitem')).toHaveCount(23);

    await expect(page.getByText('Index ready', { exact: true })).toHaveCount(3, { timeout: 30_000 });
    const workspace = page.getByRole('region', { name: 'Applicant workspace' });
    for (const { name } of profiles) await workspace.getByLabel(`Select ${name}`).check();
    await workspace.getByRole('button', { name: 'Evaluate selected (3)' }).click();
    const ranked = workspace.getByRole('table', { name: 'Current ranked applicants' });
    await expect(ranked.getByRole('row')).toHaveCount(4, { timeout: 30_000 });
    for (const [index, { name, excerpt }] of profiles.entries()) {
      const row = ranked.getByRole('row').nth(index + 1);
      await expect(row).toContainText(name);
      await row.getByRole('button', { name: 'View evaluation' }).click();
      const dialog = page.getByRole('dialog', { name: `Evaluation details for ${name}` });
      const reason = ['individual_contribution', 'claim_without_context', 'ambiguous_responsibility'][index];
      await expect(dialog.getByText(reason, { exact: true }).first()).toBeVisible();
      await expect(dialog.getByText(excerpt, { exact: true })).toBeVisible();
      await page.keyboard.press('Escape');
    }

    await ranked.getByLabel('Select Mira Chen').check();
    await ranked.getByLabel('Select Noah Patel').check();
    await workspace.getByRole('button', { name: 'Compare selected (2)' }).click();
    const comparison = page.getByRole('dialog', { name: 'Applicant comparison' });
    await expect(comparison.getByText('Partially Supported (50 pts)')).toBeVisible();
    await page.keyboard.press('Escape');

    await clearSettings(page);
    await page.reload();
    await expect(ranked).toHaveCount(0);
    const history = workspace.getByRole('table', { name: 'Historical and stale applicants' });
    await expect(history.getByRole('row')).toHaveCount(4);
    await history.getByRole('row').filter({ hasText: 'Mira Chen' })
      .getByRole('button', { name: 'View evaluation' }).click();
    await expect(page.getByRole('dialog').getByText(/Evaluation is historical/)).toBeVisible();
    await expect(page.getByRole('dialog').getByText(profiles[0].excerpt, { exact: true })).toBeVisible();
  });

  test('synthetic recruiter journey', async ({ page }) => {
    // 1. Ensure independent demo LLM + embedding are active in settings
    await ensureDemoConfigured(page);

    // 2. Verify 'Synthetic demo' label visible on dashboard
    await page.goto('/');
    await expect(page.getByText('Synthetic demo')).toBeVisible();

    // 3. Navigate to Vacancies and create unique synthetic vacancy
    await page.getByRole('link', { name: 'Vacancies', exact: true }).click();
    const vacancyTitle = `Synthetic SQL role ${Date.now()}`;
    await page.getByLabel('Vacancy title').fill(vacancyTitle);
    await page.getByRole('button', { name: 'Create vacancy' }).click();

    // Open newly created vacancy workspace
    const vacancyRow = page
      .getByRole('list', { name: 'Vacancy list' })
      .getByRole('listitem')
      .filter({ hasText: vacancyTitle });
    await expect(vacancyRow).toBeVisible();
    await vacancyRow.getByRole('link', { name: 'Open workspace' }).click();
    await expect(page.getByRole('heading', { name: vacancyTitle })).toBeVisible();

    // 4. Enter vacancy description and save
    await page.getByRole('textbox', { name: 'Description' }).fill('SQL development experience required.');
    await page.getByRole('button', { name: 'Save description' }).click();
    await expect(page.getByText('Vacancy saved.')).toBeVisible();

    // 5. Suggest criteria from description and await completion
    await page.getByRole('button', { name: 'Suggest criteria' }).click();
    await expect(page.getByText('Suggestions ready')).toBeVisible({ timeout: 30000 });

    // 6. Use suggestions, set Weight 100, approve immutable criteria
    await page.getByRole('button', { name: 'Use suggestions' }).click();
    await page.getByLabel('Weight', { exact: true }).fill('100');
    await page.getByRole('button', { name: 'Approve criteria' }).click();
    await expect(page.getByText('Criteria approved and made immutable.')).toBeVisible();

    // 7. Ingest synthetic PDF CV
    await page.getByLabel('CV files').setInputFiles('tests/fixtures/synthetic-sql.pdf');
    await page.getByRole('button', { name: 'Upload CVs' }).click();
    await expect(page.getByText('Accepted', { exact: true })).toBeVisible({ timeout: 15000 });
    await expect(page.getByText('Extract: succeeded')).toBeVisible({ timeout: 30000 });

    // 8. Follow review profile link and inspect extracted source evidence
    await page.getByRole('link', { name: 'Review profile' }).click();
    await expect(page.getByText('Built SQL reports.')).toBeVisible({ timeout: 30000 });

    // 9. Confirm SQL claim, record explicit draft correction with reason, approve profile
    await page.getByLabel('Confirm SQL claim').check();
    await page.locator('#display-name-input').fill('Alice Verified Candidate');
    await page.locator('#correction-reason').fill('Verified primary SQL skill against source excerpt.');
    await page.getByTestId('submit-correction-button').click();
    await expect(page.getByText('Corrected draft profile created.')).toBeVisible();

    await page.getByRole('button', { name: 'Approve profile' }).click();
    await expect(page.getByText('Profile approved and made immutable.')).toBeVisible();

    // 10. Navigate back to vacancy workspace and await index ready
    await page.getByRole('link', { name: 'Back to vacancy' }).click();
    await expect(page.getByText('Index ready')).toBeVisible({ timeout: 30000 });

    // 11. Run evaluation and await demonstrated match
    await page.getByRole('button', { name: 'Evaluate', exact: true }).click();
    await expect(page.getByText('Demonstrated match')).toBeVisible({ timeout: 30000 });

    // 12. Open evaluation details and verify explicit presence reason
    await page.getByRole('button', { name: 'View evaluation' }).click();
    await expect(page.getByText('explicit_presence')).toBeVisible({ timeout: 30000 });

    // 13. Record manual review decision (shortlist + reason) and note
    const detailDialog = page.getByRole('dialog', { name: /Evaluation details for Alice Verified Candidate/ });
    await expect(detailDialog).toBeVisible();
    await detailDialog.getByLabel('Shortlist').check();
    await detailDialog.getByLabel('Decision reason').fill('Demonstrated strong SQL reports capability.');
    await detailDialog.getByLabel('Note (optional)').fill('Scheduled for team technical interview.');
    await detailDialog.getByRole('button', { name: 'Save decision & note' }).click();
    await expect(detailDialog.getByText('Review recorded.')).toBeVisible();

    // 14. Close dialog and verify state persistence across reload
    await page.keyboard.press('Escape');
    await expect(detailDialog).not.toBeVisible();
    await expect(page.getByText('Shortlisted').first()).toBeVisible();

    await page.reload();
    await expect(page.getByText('Shortlisted').first()).toBeVisible();
  });

  test('normal unconfigured startup behavior is unaffected', async ({ page }) => {
    // Clear settings to simulate clean unconfigured startup
    await clearSettings(page);

    // AI settings show unconfigured
    await page.goto('/settings');
    await expect(page.getByText('Not configured')).toHaveCount(2);

    // Dashboard remains accessible and shows normal welcome
    await page.goto('/');
    await expect(page.getByRole('heading', { name: 'Your local hiring workspace' })).toBeVisible();

    // Manual vacancy workflow operates normally without AI
    await page.goto('/vacancies');
    const manualTitle = `Unconfigured Manual Role ${Date.now()}`;
    await page.getByLabel('Vacancy title').fill(manualTitle);
    await page.getByLabel('Description (optional)').fill('Role created without AI configuration.');
    await page.getByRole('button', { name: 'Create vacancy' }).click();

    const row = page
      .getByRole('list', { name: 'Vacancy list' })
      .getByRole('listitem')
      .filter({ hasText: manualTitle });
    await expect(row).toBeVisible();
    await row.getByRole('link', { name: 'Open workspace' }).click();
    await expect(page.getByRole('heading', { name: manualTitle })).toBeVisible();
    await expect(page.getByText('AI settings are not fully configured')).toBeVisible();
  });
});
