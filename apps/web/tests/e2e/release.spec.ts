import { expect, test, type Page } from '@playwright/test';

/** Helper to clear AI settings through the real API. */
async function clearSettings(page: Page) {
  const response = await page.request.get('/api/v1/settings');
  if (response.ok()) {
    const body = (await response.json()) as {
      llm?: { revision: number };
      embedding?: { revision: number };
    };
    for (const capability of ['llm', 'embedding'] as const) {
      if (body[capability]?.revision !== undefined) {
        await page.request.delete(`/api/v1/settings/${capability}`, {
          data: { expected_revision: body[capability]!.revision },
          headers: { 'content-type': 'application/json' },
        });
      }
    }
  }
}

test.describe('local release boundary and manual recruiting', () => {
  test.beforeEach(async ({ page }) => {
    await clearSettings(page);
  });

  test('unconfigured startup: healthy system, worker heartbeat, zero console errors, zero auth cookies or tenant controls', async ({
    page,
    request,
  }) => {
    const pageErrors: string[] = [];
    page.on('pageerror', err => pageErrors.push(err.message));
    page.on('console', msg => {
      if (msg.type() === 'error') {
        pageErrors.push(msg.text());
      }
    });

    // 1. Verify health endpoint reports ok and database ready
    const health = await request.get('/api/v1/health');
    expect(health.status()).toBe(200);
    expect(await health.json()).toEqual({ status: 'ok', database: 'ready' });

    // 2. Verify worker heartbeat and job processing vitality
    // Creating a candidate and deleting it issues an asynchronous candidates.delete job
    const probeCand = await request.post('/api/v1/candidates', {
      data: { display_name: 'Worker Heartbeat Probe' },
    });
    expect(probeCand.ok()).toBeTruthy();
    const probeData = (await probeCand.json()) as { id: string };

    const deleteResp = await request.delete(`/api/v1/candidates/${probeData.id}`);
    expect(deleteResp.status()).toBe(202);
    const deleteJob = (await deleteResp.json()) as { id: string; status: string };

    // Poll until worker executes the job to succeeded status
    await expect
      .poll(
        async () => {
          const poll = await request.get(`/api/v1/jobs/${deleteJob.id}`);
          if (!poll.ok()) return 'error';
          const pollData = (await poll.json()) as { status: string };
          return pollData.status;
        },
        { timeout: 30000, intervals: [500, 1000] }
      )
      .toBe('succeeded');

    // 3. Load dashboard cleanly with zero page errors
    await page.goto('/');
    await expect(page.getByRole('heading', { name: 'Your local hiring workspace' })).toBeVisible();
    await expect(page.getByText('Database connected')).toBeVisible();
    await expect(page.getByRole('button', { name: 'Check connection' })).toBeVisible();
    expect(pageErrors).toEqual([]);

    // 4. Confirm zero auth cookies or tenant isolation records
    const cookies = await page.context().cookies();
    expect(cookies).toEqual([]);
    await expect(page.locator('input[type="password"]')).toHaveCount(0);
    await expect(page.getByRole('link', { name: /login|sign in|register|auth/i })).toHaveCount(0);
    await expect(page.getByText(/tenant|organization|switch organization/i)).toHaveCount(0);
  });

  test('pure manual recruiting operates end-to-end without any AI configuration', async ({ page }) => {
    await page.goto('/vacancies');
    await expect(page.getByRole('heading', { name: 'Requirements you can inspect' })).toBeVisible();

    // Create vacancy without any AI keys or configuration
    const vacancyTitle = `Manual Release Role ${Date.now()}`;
    await page.getByLabel('Vacancy title').fill(vacancyTitle);
    await page.getByLabel('Description (optional)').fill('Manual evaluation role with no AI.');
    await page.getByRole('button', { name: 'Create vacancy' }).click();

    const row = page
      .getByRole('list', { name: 'Vacancy list' })
      .getByRole('listitem')
      .filter({ hasText: vacancyTitle });
    await expect(row).toBeVisible();
    await row.getByRole('link', { name: 'Open workspace' }).click();

    // Verify AI settings unconfigured notification
    await expect(page.getByText('AI settings are not fully configured')).toBeVisible();

    // Define and approve manual criterion
    await page.getByLabel('Criterion 1 name').fill('Systems Architecture');
    await page.getByLabel('Criterion 1 skill').fill('Distributed Systems');
    await expect(page.getByText('ACTIVE WEIGHT TOTAL: 100 / 100')).toBeVisible();
    await page.getByRole('button', { name: 'Save criteria draft' }).click();
    await expect(page.getByText('Criteria draft saved.')).toBeVisible();

    await page.getByRole('button', { name: 'Approve criteria' }).click();
    await expect(page.getByText('Criteria approved and made immutable.')).toBeVisible();

    const approvedTable = page.getByRole('table', { name: 'Approved criteria' });
    await expect(
      approvedTable.getByRole('cell', { name: 'Systems Architecture', exact: true }).first()
    ).toBeVisible();

    // Create and attach manual candidate
    await page.getByLabel('New candidate name').fill('Manual Candidate Alpha');
    await page.getByRole('button', { name: 'Create and attach' }).click();
    await expect(page.getByText('Candidate created and attached to this vacancy.')).toBeVisible();

    // Verify candidate in attached list and workspace
    const attachedList = page.getByRole('list', { name: 'Attached candidates' });
    await expect(attachedList.getByText('Manual Candidate Alpha')).toBeVisible();

    const workspace = page.getByRole('region', { name: 'Applicant workspace' });
    await expect(workspace.getByText('Manual Candidate Alpha')).toBeVisible();
    const evalButton = workspace.getByRole('button', { name: 'Evaluate', exact: true });
    await expect(evalButton).toBeDisabled();

    // Reload page to verify persistence without any auth or external service
    await page.reload();
    await expect(
      page.getByRole('table', { name: 'Approved criteria' }).getByRole('cell', { name: 'Systems Architecture', exact: true }).first()
    ).toBeVisible();
    await expect(page.getByRole('list', { name: 'Attached candidates' }).getByText('Manual Candidate Alpha')).toBeVisible();
  });

  test('boundary security: rejects hostile Host, Origin, and boundary spoofing headers', async ({
    request,
  }) => {
    // 1. Hostile Host header
    const hostileHost = await request.get('/api/v1/health', {
      headers: { host: 'evil.test:3000' },
    });
    expect(hostileHost.status()).toBe(403);

    // 2. Hostile Origin header on mutation
    const hostileOrigin = await request.post('/api/v1/vacancies', {
      headers: { origin: 'https://evil.test' },
      data: { title: 'Hostile Vacancy' },
    });
    expect(hostileOrigin.status()).toBe(403);

    // 3. Spoofed x-tv-original-* internal header
    const spoofedOriginal = await request.get('/api/v1/health', {
      headers: { 'x-tv-original-host': 'localhost:3000' },
    });
    expect(spoofedOriginal.status()).toBe(403);

    // 4. Spoofed forwarded headers
    const forwarded = await request.get('/api/v1/health', {
      headers: { 'x-forwarded-host': 'localhost:3000' },
    });
    expect(forwarded.status()).toBe(403);

    const rfcForwarded = await request.get('/api/v1/health', {
      headers: { forwarded: 'for=192.0.2.60;proto=http;by=203.0.113.43' },
    });
    expect(rfcForwarded.status()).toBe(403);

    // 5. Malformed mutation content type
    const malformed = await request.post('/api/v1/vacancies', {
      headers: { 'content-type': 'text/plain' },
      data: 'invalid plain text payload',
    });
    expect(malformed.status()).toBe(415);
  });
});
