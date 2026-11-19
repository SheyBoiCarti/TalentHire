import { expect, test, type Page } from '@playwright/test';

const SYNTHETIC_PDF_B64 =
  'JVBERi0xLjMKJeLjz9MKMSAwIG9iago8PAovUHJvZHVjZXIgKHB5cGRmKQo+PgplbmRvYmoKMiAwIG9iago8PAovVHlwZSAvUGFnZXMKL0NvdW50IDEKL0tpZHMgWyA0IDAgUiBdCj4+CmVuZG9iagozIDAgb2JqCjw8Ci9UeXBlIC9DYXRhbG9nCi9QYWdlcyAyIDAgUgo+PgplbmRvYmoKNCAwIG9iago8PAovVHlwZSAvUGFnZQovUmVzb3VyY2VzIDw8Ci9Gb250IDw8Ci9GMSA1IDAgUgo+Pgo+PgovTWVkaWFCb3ggWyAwLjAgMC4wIDIwMCAyMDAgXQovUGFyZW50IDIgMCBSCi9Db250ZW50cyA2IDAgUgo+PgplbmRvYmoKNSAwIG9iago8PAovVHlwZSAvRm9udAovU3VidHlwZSAvVHlwZTEKL0Jhc2VGb250IC9IZWx2ZXRpY2EKPj4KZW5kb2JqCjYgMCBvYmoKPDwKL0xlbmd0aCA0OQo+PgpzdHJlYW0KQlQgL0YxIDEyIFRmIDEwIDEwMCBUZCAoQnVpbHQgU1FMIHJlcG9ydHMuKSBUaiBFVAplbmRzdHJlYW0KZW5kb2JqCnhyZWYKMCA3CjAwMDAwMDAwMDAgNjU1MzUgZiAKMDAwMDAwMDAxNSAwMDAwMCBuIAowMDAwMDAwMDU0IDAwMDAwIG4gCjAwMDAwMDAxMTMgMDAwMDAgbiAKMDAwMDAwMDE2MiAwMDAwMCBuIAowMDAwMDAwMjk0IDAwMDAwIG4gCjAwMDAwMDAzNjQgMDAwMDAgbiAKdHJhaWxlcgo8PAovU2l6ZSA3Ci9Sb290IDMgMCBSCi9JbmZvIDEgMCBSCj4+CnN0YXJ0eHJlZgo0NjMKJSVFT0YK';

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

test.describe('manual review, evidence detail, and candidate comparison', () => {
  test.beforeEach(async ({ page }) => {
    await clearSettings(page);
  });

  test('detail drawer keyboard navigation, manual note, and shortlist flow', async ({ page }) => {
    // 1. Create a vacancy
    await page.goto('/vacancies');
    await page.getByLabel('Vacancy title').fill('Review E2E Role');
    await page.getByLabel('Description (optional)').fill('Vacancy for manual review and evidence testing.');
    await page.getByRole('button', { name: 'Create vacancy' }).click();
    const row1 = page
      .getByRole('list', { name: 'Vacancy list' })
      .getByRole('listitem')
      .filter({ hasText: 'Review E2E Role' });
    await expect(row1).toBeVisible();
    await row1.getByRole('link', { name: 'Open workspace' }).click();

    // 2. Attach a manual candidate
    await page.getByLabel('New candidate name').fill('Review Candidate One');
    await page.getByRole('button', { name: 'Create and attach' }).click();
    await expect(page.getByText('Candidate created and attached to this vacancy.')).toBeVisible();

    const workspace = page.getByRole('region', { name: 'Applicant workspace' });
    await expect(workspace.getByText('Review Candidate One')).toBeVisible();

    // 3. Open evaluation detail dialog
    await workspace.getByRole('button', { name: 'Details' }).click();
    const detailDialog = page.getByRole('dialog', { name: /Evaluation details for Review Candidate One/ });
    await expect(detailDialog).toBeVisible();

    // 4. Test keyboard Escape closes detail dialog
    await page.keyboard.press('Escape');
    await expect(detailDialog).not.toBeVisible();

    // 5. Re-open detail and save a manual note (note only, no reason required)
    await workspace.getByRole('button', { name: 'Details' }).click();
    await expect(detailDialog).toBeVisible();

    await detailDialog.getByLabel('Note (optional)').fill('First impressions: strong background.');
    await detailDialog.getByRole('button', { name: 'Save decision & note' }).click();

    await expect(detailDialog.getByText('Review recorded.')).toBeVisible();
    await expect(detailDialog.getByText('First impressions: strong background.')).toBeVisible();
    await expect(detailDialog.getByText('Note', { exact: true })).toBeVisible();

    // 6. Record Shortlist decision (requires reason)
    await detailDialog.getByLabel('Shortlist').check();
    await expect(detailDialog.getByLabel('Decision reason')).toBeVisible();

    await detailDialog.getByLabel('Decision reason').fill('Passed initial screening and resume review.');
    await detailDialog.getByLabel('Note (optional)').fill('Invited to phone interview.');
    await detailDialog.getByRole('button', { name: 'Save decision & note' }).click();

    await expect(detailDialog.getByText('Review recorded.')).toBeVisible();
    await expect(detailDialog.getByText('Shortlisted').first()).toBeVisible();
    await expect(detailDialog.getByText('Passed initial screening and resume review.')).toBeVisible();

    // 7. Close detail dialog with Escape and verify table shows "Shortlisted"
    await page.keyboard.press('Escape');
    await expect(detailDialog).not.toBeVisible();
    await expect(workspace.getByText('Shortlisted')).toBeVisible();
  });

  test('refuses comparison of unassessed or incompatible applicants and supports escape key', async ({ page }) => {
    // 1. Create a vacancy
    await page.goto('/vacancies');
    await page.getByLabel('Vacancy title').fill('Comparison Refusal Vacancy');
    await page.getByRole('button', { name: 'Create vacancy' }).click();
    const row2 = page
      .getByRole('list', { name: 'Vacancy list' })
      .getByRole('listitem')
      .filter({ hasText: 'Comparison Refusal Vacancy' });
    await expect(row2).toBeVisible();
    await row2.getByRole('link', { name: 'Open workspace' }).click();

    // 2. Attach two candidates
    await page.getByLabel('New candidate name').fill('Candidate Alpha');
    await page.getByRole('button', { name: 'Create and attach' }).click();
    await expect(page.getByText('Candidate created and attached to this vacancy.')).toBeVisible();

    await page.getByLabel('New candidate name').fill('Candidate Beta');
    await page.getByRole('button', { name: 'Create and attach' }).click();
    await expect(page.getByText('Candidate created and attached to this vacancy.')).toBeVisible();

    const workspace = page.getByRole('region', { name: 'Applicant workspace' });
    await expect(workspace.getByText('Candidate Alpha')).toBeVisible();
    await expect(workspace.getByText('Candidate Beta')).toBeVisible();

    // 3. Select both candidates using their checkboxes
    await page.getByRole('checkbox', { name: 'Select Candidate Alpha' }).check();
    await page.getByRole('checkbox', { name: 'Select Candidate Beta' }).check();

    // 4. Compare button is now enabled
    const compareButton = page.getByRole('button', { name: 'Compare selected (2)' });
    await expect(compareButton).toBeVisible();
    await compareButton.click();

    // 5. Comparison modal opens and displays refusal banner for unassessed/stale evaluations
    const compareDialog = page.getByRole('dialog', { name: 'Applicant comparison' });
    await expect(compareDialog).toBeVisible();
    await expect(
      compareDialog.getByRole('heading', { name: 'Comparison Refused: Incompatible or Stale Evaluations' })
    ).toBeVisible();
    await expect(compareDialog.getByText(/Cannot compare applicants/)).toBeVisible();

    // 6. Escape key closes comparison modal
    await page.keyboard.press('Escape');
    await expect(compareDialog).not.toBeVisible();
  });

  test('uploaded CV evidence links point to candidate document content', async ({ page }) => {
    // 1. Configure mock LLM
    await page.goto('/settings');
    const llm = page.getByRole('form', { name: 'Language model settings' });
    await llm.locator('#llm-provider').selectOption('mock');
    await llm.locator('#llm-model').fill('synthetic-v1');
    await llm.locator('#llm-hosted').uncheck();
    await llm.getByRole('button', { name: 'Save and activate' }).click();
    await expect(llm.getByText('Settings saved and active.')).toBeVisible();

    // 2. Create vacancy
    await page.goto('/vacancies');
    await page.getByLabel('Vacancy title').fill('Evidence Link Vacancy');
    await page.getByRole('button', { name: 'Create vacancy' }).click();
    const row3 = page
      .getByRole('list', { name: 'Vacancy list' })
      .getByRole('listitem')
      .filter({ hasText: 'Evidence Link Vacancy' });
    await expect(row3).toBeVisible();
    await row3.getByRole('link', { name: 'Open workspace' }).click();

    // 3. Upload CV
    const pdfBuffer = Buffer.from(SYNTHETIC_PDF_B64, 'base64');
    await page.locator('#cv-upload-input').setInputFiles({
      name: 'evidence_doc.pdf',
      mimeType: 'application/pdf',
      buffer: pdfBuffer,
    });
    await page.getByRole('button', { name: 'Upload CVs' }).click();

    await expect(page.getByText('Accepted', { exact: true })).toBeVisible({ timeout: 15000 });
    await expect(page.getByText('Extract: succeeded')).toBeVisible({ timeout: 20000 });

    // 4. Open evaluation details from the workspace table
    const workspace = page.getByRole('region', { name: 'Applicant workspace' });
    await workspace.getByRole('button', { name: 'Details' }).first().click();

    const detailDialog = page.getByRole('dialog', { name: /Evaluation details for/ });
    await expect(detailDialog).toBeVisible();

    // 5. Document download link is present and points to /api/v1/documents/{id}/content
    const docLink = detailDialog.getByRole('link', { name: 'Original Document' });
    await expect(docLink).toBeVisible();
    const href = await docLink.getAttribute('href');
    expect(href).toMatch(/^\/api\/v1\/documents\/[0-9a-f-]+\/content$/);
  });
});
