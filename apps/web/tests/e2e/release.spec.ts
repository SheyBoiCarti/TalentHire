import { expect, test, type Page } from '@playwright/test';
import { addManualApplicant, addSkillCriterion, createVacancy } from './ranking-helpers';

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

    // 3. Load dashboard cleanly and verify System health in Settings with zero page errors
    await page.goto('/');
    await expect(page.getByRole('heading', { name: 'Dashboard' })).toBeVisible();
    await page.goto('/settings#system-health');
    const healthSection = page.getByRole('region', { name: 'System health', exact: true });
    await expect(healthSection.getByText('Database connected')).toBeVisible();
    await expect(healthSection.getByRole('button', { name: 'Check connection' })).toBeVisible();
    await page.goto('/');
    expect(pageErrors).toEqual([]);

    // 4. Confirm zero auth cookies or tenant isolation records
    const cookies = await page.context().cookies();
    expect(cookies).toEqual([]);
    await expect(page.locator('input[type="password"]')).toHaveCount(0);
    await expect(page.getByRole('link', { name: /login|sign in|register|auth/i })).toHaveCount(0);
    await expect(page.getByText(/tenant|organization|switch organization/i)).toHaveCount(0);
  });

  test('pure manual recruiting operates end-to-end without any AI configuration', async ({ page }) => {
    const title = `Manual Release Role ${Date.now()}`;
    await createVacancy(page, title, 'Manual review role with no AI.');
    await page.getByRole('tab', { name: 'Applicants' }).click();
    await page.getByRole('button', { name: 'Upload CVs', exact: true }).click();
    const upload = page.getByRole('dialog', { name: 'Upload CVs' });
    await expect(upload.getByRole('button', { name: 'Upload CVs', exact: true })).toBeDisabled();
    await page.keyboard.press('Escape');
    await expect(upload).toHaveCount(0);
    await addSkillCriterion(page, 'Systems Architecture', 'Distributed Systems');
    await page.getByRole('button', { name: 'Save criteria draft' }).click();
    await expect(page.getByText('Criteria draft saved.')).toBeVisible();
    await page.getByRole('button', { name: 'Use these criteria' }).click();
    await expect(page.getByRole('heading', { name: 'Active criteria · Version 1' })).toBeVisible();
    await page.getByRole('tab', { name: 'Applicants' }).click();
    await addManualApplicant(page, 'Manual Candidate Alpha');
    await page.getByRole('button', { name: 'View all applicants' }).click();
    const applicants = page.getByRole('table', { name: 'Applicant matches' });
    await expect(applicants.getByText('Manual Candidate Alpha')).toBeVisible();
    await expect(applicants.getByText('No CV uploaded', { exact: true })).toBeVisible();
    await page.reload();
    await page.getByRole('button', { name: 'View all applicants' }).click();
    await expect(applicants.getByText('Manual Candidate Alpha')).toBeVisible();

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
