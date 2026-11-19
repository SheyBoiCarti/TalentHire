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
