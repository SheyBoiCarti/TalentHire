import { expect, test } from '@playwright/test';
import { activateLanguageModel, addManualApplicant, captureWorkspace, clearSettings, createVacancy } from './ranking-helpers';

test('handles CVs before active criteria, mixed uploads, dropped batch, replacement, and full-pool search', async ({ page }) => {
  test.setTimeout(90_000);
  await clearSettings(page);
  await createVacancy(page, 'Workspace batch recovery', 'Looking for SQL skills.');
  const vacancy = new URL(page.url()).pathname;
  const uploadTrigger = page.getByRole('button', { name: 'Upload CVs', exact: true });
  await uploadTrigger.click();
  const initialDialog = page.getByRole('dialog', { name: 'Upload CVs' });
  await expect(initialDialog.getByRole('button', { name: 'Upload CVs', exact: true })).toBeDisabled();
  await page.keyboard.press('Escape');
  await expect(initialDialog).toHaveCount(0);
  await expect(uploadTrigger).toBeFocused();

  await activateLanguageModel(page);
  await page.goto(vacancy);
  await uploadTrigger.click();
  const upload = page.getByRole('dialog', { name: 'Upload CVs' });
  const file = upload.getByLabel('CV files');
  await expect(file).toBeEnabled();
  await file.focus();
  await expect(file).toBeFocused();
  const { readFileSync } = await import('node:fs');
  const sqlPdfBytes = Array.from(readFileSync('tests/fixtures/synthetic-sql.pdf'));
  const distinctSqlPdfBytes = Array.from(readFileSync('tests/fixtures/synthetic-sql-two-pages.pdf'));
  await file.setInputFiles([
    { name: 'Readable.pdf', mimeType: 'application/pdf', buffer: readFileSync('tests/fixtures/synthetic-sql.pdf') },
    { name: 'Broken.pdf', mimeType: 'application/pdf', buffer: Buffer.from('invalid PDF') },
  ]);
  await expect(upload.getByRole('list', { name: 'Selected CV files' })).toContainText('Broken.pdf');
  await upload.getByRole('button', { name: 'Close upload dialog' }).click();
  await expect(upload).toHaveCount(0);
  await expect(uploadTrigger).toBeFocused();
  await page.getByRole('tab', { name: 'Overview' }).click();
  await page.getByRole('tab', { name: 'Applicants' }).click();
  await uploadTrigger.click();
  await expect(upload.getByRole('list', { name: 'Selected CV files' })).toContainText('Readable.pdf');

  const batchIds: Array<string | null> = [];
  await page.route('**/api/v1/vacancies/*/uploads?batch_id=*', async (route) => {
    batchIds.push(new URL(route.request().url()).searchParams.get('batch_id'));
    if (batchIds.length === 1) {
      const completed = await route.fetch();
      expect(completed.ok()).toBeTruthy();
      await route.abort();
    } else {
      await route.continue();
    }
  });
  const submit = upload.getByRole('button', { name: 'Upload CVs', exact: true });
  await submit.click();
  await expect(upload.getByText(/upload response was lost/)).toBeVisible();
  await submit.click();
  await expect(upload.getByText('1 uploaded · 1 need a readable file', { exact: true })).toBeVisible();
  // Rejected receipt keeps the upload dialog open for immediate review/recovery.
  await expect(upload).toBeVisible();
  expect(batchIds).toHaveLength(2);
  expect(batchIds[0]).toBeTruthy();
  expect(batchIds[0]).toBe(batchIds[1]);
  await page.unroute('**/api/v1/vacancies/*/uploads?batch_id=*');

  // Dropping outside the dropzone (e.g. on dialog header) does not navigate the browser.
  const currentUrl = page.url();
  await upload.getByRole('heading', { name: 'Upload CVs' }).evaluate((element, bytes) => {
    const dt = new DataTransfer();
    dt.items.add(new File([new Uint8Array(bytes)], 'Outside.pdf', { type: 'application/pdf' }));
    element.dispatchEvent(new DragEvent('drop', { dataTransfer: dt, bubbles: true, cancelable: true }));
  }, sqlPdfBytes);
  expect(page.url()).toBe(currentUrl);
  await expect(upload.getByRole('list', { name: 'Selected CV files' })).toHaveCount(0);

  // Drop a distinct valid file via the dropzone and verify auto-close when all items succeed.
  const dropzone = upload.getByLabel('CV file dropzone');
  await dropzone.evaluate((element, bytes) => {
    const dt = new DataTransfer();
    dt.items.add(new File([new Uint8Array(bytes)], 'Dropped.pdf', { type: 'application/pdf' }));
    element.dispatchEvent(new DragEvent('drop', { dataTransfer: dt, bubbles: true, cancelable: true }));
  }, distinctSqlPdfBytes);
  await expect(upload.getByRole('list', { name: 'Selected CV files' })).toContainText('Dropped.pdf');
  await submit.click();
  await expect(upload).toHaveCount(0);
  await expect(uploadTrigger).toBeFocused();
  await expect(page.getByText('1 uploaded · 0 need a readable file', { exact: true })).toBeVisible();

  await page.getByText('Upload receipts', { exact: true }).click();
  await expect(page.getByText(/1 accepted · 1 need a readable file/)).toBeVisible();
  await page.getByText('Upload receipts', { exact: true }).click();
  const counts = page.getByRole('status', { name: 'CV processing counts' });
  await expect(counts).toContainText('2 awaiting criteria', { timeout: 20_000 });
  await expect(counts).toContainText('1 need a readable file');

  await page.getByRole('button', { name: 'Needs a readable file', exact: true }).click();
  const broken = page.getByRole('article').filter({ hasText: 'Broken.pdf' });
  await broken.getByText('Replace CV', { exact: true }).click();
  if (process.env.TALENTHIRE_SCREENSHOTS) {
    for (const width of [1440, 1024, 768, 390, 320]) {
      await page.setViewportSize({ width, height: 980 });
      await captureWorkspace(page, 'file-recovery', width);
    }
  }
  await broken.getByLabel('Replacement CV').setInputFiles('tests/fixtures/synthetic-sql.pdf');
  await broken.getByRole('button', { name: 'Upload replacement' }).click();
  await expect(counts).toContainText('3 awaiting criteria', { timeout: 20_000 });
  await expect(counts).toContainText('0 need a readable file');

  await page.getByRole('button', { name: 'Set criteria to start ranking' }).click();
  await expect(page.getByRole('tab', { name: 'Criteria' })).toHaveAttribute('aria-selected', 'true');
  await page.getByRole('button', { name: 'Add a criterion' }).click();
  await page.getByLabel('Criterion 1 name').fill('SQL');
  await page.getByLabel('Criterion 1 skill').fill('SQL');
  await page.getByRole('button', { name: 'Use these criteria' }).click();
  await page.getByRole('tab', { name: 'Applicants' }).click();
  await expect(counts).toContainText('3 ranked', { timeout: 20_000 });
  await page.getByRole('button', { name: 'Top matches', exact: true }).click();
  await page.getByRole('searchbox', { name: 'Search applicants' }).fill('Readable.pdf');
  const rows = page.getByRole('table', { name: 'Applicant matches' }).locator('tbody').getByRole('row');
  await expect(rows).toHaveCount(1);
  await expect(rows.first()).toContainText('100 out of 100');

  await addManualApplicant(page, 'Unranked search candidate');
  await page.getByRole('searchbox', { name: 'Search applicants' }).fill('Unranked search candidate');
  await expect(rows).toHaveCount(1);
  await expect(rows.first()).toContainText('Unranked search candidate');
  await expect(rows.first()).toContainText('No CV uploaded');

  // Closed vacancy disables upload submission while preserving stored upload receipts
  await page.getByRole('tab', { name: 'Overview' }).click();
  page.once('dialog', (dialog) => dialog.accept());
  await page.getByRole('button', { name: 'Close vacancy' }).click();
  await expect(page.getByText('Vacancy closed.')).toBeVisible();
  await page.getByRole('tab', { name: 'Applicants' }).click();
  await uploadTrigger.click();
  await expect(upload.getByText('Reopen the vacancy to upload CVs.')).toBeVisible();
  await expect(upload.getByRole('button', { name: 'Upload CVs', exact: true })).toBeDisabled();
  await upload.getByRole('button', { name: 'Cancel' }).click();
  await page.getByText('Upload receipts', { exact: true }).click();
  await expect(page.getByText(/1 accepted · 1 need a readable file/)).toBeVisible();
});

test('warns on duplicate CV in the same vacancy and allows explicit separate applicant upload', async ({ page }) => {
  test.setTimeout(90_000);
  await clearSettings(page);
  await activateLanguageModel(page);
  await createVacancy(page, 'Duplicate CV test role', 'Looking for SQL skills.');
  const { readFileSync } = await import('node:fs');
  const sqlBytes = readFileSync('tests/fixtures/synthetic-sql.pdf');

  const uploadTrigger = page.getByRole('button', { name: 'Upload CVs', exact: true });
  const upload = page.getByRole('dialog', { name: 'Upload CVs' });

  await uploadTrigger.click();
  await upload.getByLabel('CV files').setInputFiles([
    { name: 'First.pdf', mimeType: 'application/pdf', buffer: sqlBytes },
  ]);
  await upload.getByRole('button', { name: 'Upload CVs', exact: true }).click();
  await expect(upload).toHaveCount(0);

  const counts = page.getByRole('status', { name: 'CV processing counts' });
  await expect(counts).toContainText('1 awaiting criteria', { timeout: 20_000 });

  await uploadTrigger.click();
  await upload.getByLabel('CV files').setInputFiles([
    { name: 'SecondCopy.pdf', mimeType: 'application/pdf', buffer: sqlBytes },
  ]);
  await upload.getByRole('button', { name: 'Upload CVs', exact: true }).click();
  await expect(upload.getByText('Already uploaded in this vacancy')).toBeVisible();
  await expect(upload.getByRole('link', { name: 'View existing applicant' })).toBeVisible();

  await upload.getByRole('button', { name: 'Upload as separate applicant' }).click();
  await expect(upload.getByText('Accepted')).toBeVisible();
  await upload.getByRole('button', { name: 'Cancel' }).click();
  await expect(counts).toContainText('2 awaiting criteria', { timeout: 20_000 });
});
