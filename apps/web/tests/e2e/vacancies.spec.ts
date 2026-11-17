import { expect, test, type Page } from '@playwright/test';

/** Manual vacancy flow starts from unconfigured AI settings; reset via the real API. */
async function clearSettings(page: Page) {
  const response = await page.request.get('/api/v1/settings');
  expect(response.ok()).toBeTruthy();
  const body = (await response.json()) as { llm: { revision: number }; embedding: { revision: number } };
  for (const capability of ['llm', 'embedding'] as const) {
    const cleared = await page.request.delete(`/api/v1/settings/${capability}`, {
      data: { expected_revision: body[capability].revision },
      headers: { 'content-type': 'application/json' },
    });
    expect(cleared.ok()).toBeTruthy();
  }
}

test.describe('vacancies', () => {
  test.beforeEach(async ({ page }) => {
    await clearSettings(page);
  });

  test('manual criteria approval, draft history and explicit candidate attach survive refresh', async ({ page }) => {
    await page.goto('/');
    await page.getByRole('link', { name: 'Open vacancies' }).click();
    await expect(page.getByRole('heading', { name: 'Requirements you can inspect' })).toBeVisible();

    // Create a vacancy with no AI configuration at all.
    await page.getByLabel('Vacancy title').fill('Synthetic role');
    await page.getByLabel('Description (optional)').fill('Synthetic vacancy used only for local tests.');
    await page.getByRole('button', { name: 'Create vacancy' }).click();
    await page.getByRole('link', { name: 'Open workspace' }).click();
    await expect(page.getByRole('heading', { name: 'Synthetic role' })).toBeVisible();
    await expect(page.getByText('AI settings are not fully configured')).toBeVisible();

    // One typed skill criterion worth exactly 100.
    await page.getByLabel('Criterion 1 name').fill('SQL');
    await page.getByLabel('Criterion 1 skill').fill('SQL');
    await expect(page.getByText('ACTIVE WEIGHT TOTAL: 100 / 100')).toBeVisible();
    await page.getByRole('button', { name: 'Save criteria draft' }).click();
    await expect(page.getByText('Criteria draft saved.')).toBeVisible();

    await page.getByRole('button', { name: 'Approve criteria' }).click();
    await expect(page.getByText('Criteria approved and made immutable.')).toBeVisible();
    const approved = page.getByRole('table', { name: 'Approved criteria' });
    await expect(approved.getByRole('cell', { name: 'SQL', exact: true }).first()).toBeVisible();

    // Reopening an approved version only creates a draft; the snapshot stays intact.
    await page.getByLabel('Criterion 1 name').fill('SQL updated');
    await page.getByRole('button', { name: 'Save criteria draft' }).click();
    await expect(page.getByText('Criteria draft saved.')).toBeVisible();
    await expect(page.getByText('Draft v2')).toBeVisible();
    await expect(approved.getByRole('cell', { name: 'SQL', exact: true }).first()).toBeVisible();

    // Explicit candidate creation and attach through the canonical application API.
    await page.getByLabel('New candidate name').fill('Synthetic One');
    await page.getByRole('button', { name: 'Create and attach' }).click();
    await expect(page.getByText('Candidate created and attached to this vacancy.')).toBeVisible();
    const attached = page.getByRole('list', { name: 'Attached candidates' });
    await expect(attached.getByText('Synthetic One')).toBeVisible();

    // Refresh proves persistence without any account or provider call.
    await page.reload();
    await expect(page.getByRole('table', { name: 'Approved criteria' }).getByRole('cell', { name: 'SQL', exact: true }).first()).toBeVisible();
    await expect(page.getByRole('list', { name: 'Attached candidates' }).getByText('Synthetic One')).toBeVisible();
    await expect(page.getByText(/sign in|log in|register/i)).toHaveCount(0);
  });
});
