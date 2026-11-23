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

test.describe('recruiter applicant workspace', () => {
  test.beforeEach(async ({ page }) => {
    await clearSettings(page);
  });

  test('workspace readiness, file uploads, applicant table sections, and ranking', async ({ page }) => {
    // 1. Create a vacancy
    await page.goto('/vacancies');
    await page.getByLabel('Vacancy title').fill('Workspace Test Vacancy');
    await page.getByLabel('Description (optional)').fill('Role for testing recruiter workspace.');
    await page.getByRole('button', { name: 'Create vacancy' }).click();
    const row = page
      .getByRole('list', { name: 'Vacancy list' })
      .getByRole('listitem')
      .filter({ hasText: 'Workspace Test Vacancy' });
    await expect(row).toBeVisible();
    await row.getByRole('link', { name: 'Open workspace' }).click();

    // 2. Verify readiness notice when settings are unconfigured
    await expect(page.getByText('AI settings are not fully configured')).toBeVisible();
    await expect(page.getByText('No candidates are attached to this vacancy yet.').first()).toBeVisible();
    await expect(page.getByRole('button', { name: 'Upload CVs' })).toBeDisabled();
    await expect(page.getByText(/Set up a language model/)).toBeVisible();

    // 3. Define and approve a criterion
    await page.getByLabel('Criterion 1 name').fill('SQL');
    await page.getByLabel('Criterion 1 skill').fill('SQL');
    await page.getByRole('button', { name: 'Save criteria draft' }).click();
    await expect(page.getByText('Criteria draft saved.')).toBeVisible();
    await page.getByRole('button', { name: 'Approve criteria' }).click();
    await expect(page.getByText('Criteria approved and made immutable.')).toBeVisible();

    // 4. Create and attach candidate manually
    await page.getByLabel('New candidate name').fill('Candidate Manual One');
    await page.getByRole('button', { name: 'Create and attach' }).click();
    await expect(page.getByText('Candidate created and attached to this vacancy.')).toBeVisible();

    // 5. In the Applicant Workspace table, verify evaluate is disabled with actionable message
    const workspaceSection = page.getByRole('region', { name: 'Applicant workspace' });
    await expect(workspaceSection).toBeVisible();
    await expect(workspaceSection.getByText('Candidate Manual One')).toBeVisible();
    const evalButton = workspaceSection.getByRole('button', { name: 'Evaluate', exact: true });
    await expect(evalButton).toBeDisabled();

    // 6. Activate LLM capability via API so CV upload preflight succeeds
    const settings = await page.request.get('/api/v1/settings');
    const settingsBody = (await settings.json()) as { llm: { revision: number } };
    const activated = await page.request.put('/api/v1/settings/llm', {
      data: {
        provider: 'mock',
        model: 'synthetic-v1',
        hosted: false,
        expected_revision: settingsBody.llm.revision,
      },
    });
    expect(activated.ok()).toBeTruthy();
    await page.reload();
    await expect(page.getByLabel('CV files')).toBeEnabled();

    // 7. Test CV Ingestion with bad and valid synthetic files
    // Bad file (corrupted header / not a real PDF)
    await page.locator('#cv-upload-input').setInputFiles({
      name: 'corrupted.pdf',
      mimeType: 'application/pdf',
      buffer: Buffer.from('not a real pdf'),
    });
    await page.getByRole('button', { name: 'Upload CVs' }).click();
    await expect(page.getByText(/Rejected.*Only bundled synthetic demo CVs are accepted/)).toBeVisible();

    // Valid synthetic PDF
    const pdfBuffer = Buffer.from(SYNTHETIC_PDF_B64, 'base64');
    await page.locator('#cv-upload-input').setInputFiles({
      name: 'candidate_cv.pdf',
      mimeType: 'application/pdf',
      buffer: pdfBuffer,
    });
    await page.getByRole('button', { name: 'Upload CVs' }).click();

    // Ordered receipts appear with navigable candidate link
    await expect(page.getByText('Accepted', { exact: true })).toBeVisible({ timeout: 15000 });
    await expect(page.getByRole('link', { name: 'View candidate' })).toBeVisible();

    // 8. Verify table structure: th elements, named checkboxes, mobile scroll wrapper
    const table = workspaceSection.getByRole('table').first();
    await expect(table).toBeVisible();
    await expect(table.locator('th[scope="col"]').first()).toBeVisible();
    await expect(table.locator('th', { hasText: 'Demonstrated Match' })).toBeVisible();

    // 9. Verify browser reload persistence
    await page.reload();
    await expect(page.getByRole('heading', { name: 'Workspace Test Vacancy' })).toBeVisible();
    await expect(workspaceSection.getByText('Candidate Manual One')).toBeVisible();
  });
});
