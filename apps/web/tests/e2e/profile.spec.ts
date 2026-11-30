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

test.describe('profile review and approval flow', () => {
  test.beforeEach(async ({ page }) => {
    await clearSettings(page);
  });

  test('upload CV, inspect source excerpt, correct draft with reason, and approve immutable profile', async ({
    page,
  }) => {
    test.setTimeout(90_000);
    // 1. Activate synthetic AI mock in settings
    await page.goto('/settings');
    const llm = page.getByRole('form', { name: 'Language model settings' });
    await llm.locator('#llm-provider').selectOption('mock');
    await llm.getByLabel('Model').fill('synthetic-v1');
    await llm.locator('#llm-hosted').uncheck();
    await llm.getByRole('button', { name: 'Save and activate' }).click();
    await expect(llm.getByText('Settings saved and active.')).toBeVisible();

    // 2. Create a vacancy
    await page.goto('/vacancies');
    await page.getByRole('button', { name: 'New vacancy', exact: true }).click();
    await page.getByLabel('Vacancy title').fill('Staff Data Engineer');
    await page.getByLabel('Description (optional)').fill('Role for testing CV ingestion and review.');
    await page.getByRole('button', { name: 'Create vacancy' }).click();
    await page.getByRole('table', { name: 'Vacancy list' }).getByRole('link', { name: 'Staff Data Engineer', exact: true }).click();
    await expect(page.getByRole('heading', { name: 'Staff Data Engineer', level: 1 })).toBeVisible();
    await page.getByRole('tab', { name: 'Applicants' }).click();

    // 3. Upload synthetic PDF CV
    const pdfBuffer = Buffer.from(SYNTHETIC_PDF_B64, 'base64');
    await page.getByRole('button', { name: 'Upload CVs', exact: true }).click();
    const upload = page.getByRole('dialog', { name: 'Upload CVs' });
    await upload.getByLabel('CV files').setInputFiles({
      name: 'alice_resume.pdf',
      mimeType: 'application/pdf',
      buffer: pdfBuffer,
    });
    await upload.getByRole('button', { name: 'Upload CVs', exact: true }).click();
    await expect(upload).toHaveCount(0);

    // Wait for extraction, then open the separate candidate profile.
    await expect(page.getByRole('status', { name: 'CV processing counts' })).toContainText('1 awaiting criteria', { timeout: 20_000 });
    await page.getByRole('button', { name: 'View all applicants' }).click();
    await page.getByLabel('Applicant actions', { exact: true }).click();
    await page.getByRole('link', { name: 'Candidate profile' }).click();
    const review = page.getByRole('region', { name: 'Profile review', exact: true });
    await expect(review).toBeVisible();
    const breadcrumbs = page.getByRole('navigation', { name: 'Breadcrumb' });
    await expect(breadcrumbs.getByRole('link', { name: 'Vacancies', exact: true })).toBeVisible();
    await expect(breadcrumbs.getByRole('link', { name: 'Staff Data Engineer', exact: true })).toBeVisible();

    await expect(page.getByRole('link', { name: 'alice_resume.pdf' })).toBeVisible();
    await expect(review).toBeVisible();

    // 6. Verify draft profile, status badge, and source evidence excerpt
    const statusBadge = page.getByTestId('profile-status-badge');
    await expect(statusBadge).toContainText('Draft v1');
    await expect(page.getByText('SQL').first()).toBeVisible();
    await expect(page.getByText(/“SQL”|‘SQL’|SQL/).first()).toBeVisible();
    await expect(page.getByText('Page 1').first()).toBeVisible();
    await expect(page.getByText(/\[.* \d+:\d+\]/)).toHaveCount(0);
    await expect(page.getByText(/: null/)).toHaveCount(0);

    // 7. Submit a draft correction with required reason
    await page.locator('#display-name-input').fill('Alice Verified Engineer');
    await expect(page.getByTestId('approve-profile-button')).toBeDisabled();
    await page
      .locator('#correction-reason')
      .fill('Verified SQL skill against primary CV source excerpt.');
    await page.getByTestId('submit-correction-button').click();

    // 8. Verify corrected draft is created (ordinal 2)
    await expect(page.getByText('Corrected draft profile created.')).toBeVisible();
    await expect(statusBadge).toContainText('Draft v2');
    await expect(page.getByRole('region', { name: 'Version history' })).toContainText('Verified SQL skill against primary CV source excerpt.');

    // 9. Approve the profile
    await page.getByTestId('approve-profile-button').click();
    await expect(page.getByText('Profile approved and made immutable.')).toBeVisible();
    await expect(statusBadge).toContainText('Approved · Immutable');
    await expect(page.getByTestId('candidate-display-name')).toHaveText('Alice Verified Engineer');

    // 10. Verify state persists across page reload
    await page.reload();
    await expect(review).toBeVisible();
    await expect(statusBadge).toContainText('Approved · Immutable');
    await expect(page.getByTestId('candidate-display-name')).toHaveText('Alice Verified Engineer');
    // Ensure approve button is gone on approved profile
    await expect(page.getByTestId('approve-profile-button')).toHaveCount(0);
    await page.setViewportSize({ width: 320, height: 780 });
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(320);
  });
});
