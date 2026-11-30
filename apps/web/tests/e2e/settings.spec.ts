import { expect, test } from '@playwright/test';

/** Reset both capabilities through the real API so scenarios stay order independent. */
async function clearSettings(page: import('@playwright/test').Page) {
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

test.describe('settings', () => {
  test.beforeEach(async ({ page }) => {
    await clearSettings(page);
  });

  test('opens unconfigured and activates the synthetic demo providers', async ({ page }) => {
    await page.goto('/settings');
    await expect(page.getByRole('heading', { name: 'AI settings', exact: true })).toBeVisible();
    const language = page.getByRole('region', { name: 'Language model', exact: true });
    const indexing = page.getByRole('region', { name: 'Embedding model', exact: true });
    await expect(language.getByRole('button', { name: 'Test connection' })).toBeVisible();
    await expect(page.getByText('Not configured')).toHaveCount(2);

    // The synthetic demo profile is configured explicitly per capability.
    const llm = page.getByRole('form', { name: 'Language model settings' });
    await llm.locator('#llm-provider').selectOption('mock');
    await llm.getByLabel('Model').fill('synthetic-v1');
    await llm.locator('#llm-hosted').uncheck();
    await llm.getByRole('button', { name: 'Test connection' }).click();
    await expect(llm.getByText('Connection check passed.')).toBeVisible();
    await expect(language.getByText('Not configured')).toBeVisible();
    await llm.getByRole('button', { name: 'Save and activate' }).click();
    await expect(llm.getByText('Settings saved and active.')).toBeVisible();

    const embedding = page.getByRole('form', { name: 'Embedding model settings' });
    await embedding.locator('#embedding-provider').selectOption('mock');
    await embedding.getByLabel('Model').fill('synthetic-v1');
    await embedding.locator('#embedding-hosted').uncheck();
    await embedding.getByRole('button', { name: 'Save and activate' }).click();
    await expect(embedding.getByText('Settings saved and active.')).toBeVisible();
    await expect(page.getByText('Settings saved and active.')).toHaveCount(2);

    await language.getByText('Configuration details', { exact: true }).click();
    await indexing.getByText('Configuration details', { exact: true }).click();
    await expect(page.getByText(/Active · revision \d+/)).toHaveCount(2);
    await expect(page.getByText('· key stored', { exact: false })).toHaveCount(0);
    await expect(page.getByText(/no key stored/i)).toHaveCount(2);
    // No account features exist anywhere in the local application.
    await expect(page.getByText(/sign in|log in|register/i)).toHaveCount(0);
    await expect(indexing.getByRole('region', { name: 'Indexing status' })).toBeVisible();

    await llm.getByRole('button', { name: 'Clear configuration' }).click();
    await page.getByRole('dialog', { name: 'Clear configuration?' }).getByRole('button', { name: 'Confirm clear' }).click();
    await expect(llm.getByText('Configuration cleared.')).toBeVisible();
    await expect(language.getByText('Not configured')).toBeVisible();
    await expect(indexing.getByText(/Active · revision/)).toBeVisible();
  });

  test('a failed connection check never activates configuration', async ({ page }) => {
    await page.goto('/settings');
    const llm = page.getByRole('form', { name: 'Language model settings' });
    await llm.locator('#llm-provider').selectOption('custom');
    await llm.getByLabel('Model').fill('synthetic-model');
    await llm.locator('#llm-base-url').fill('http://localhost:9/v1');
    await llm.locator('#llm-hosted').uncheck();
    await llm.getByRole('button', { name: 'Test connection' }).click();
    await expect(page.getByText(/Connection check failed/i)).toBeVisible();
    await expect(page.getByText('Not configured')).toHaveCount(2);
  });

  test('filters provider options and requires fresh consent after changing destinations', async ({ page }) => {
    await page.goto('/settings');
    const llm = page.getByRole('form', { name: 'Language model settings' });
    const embeddings = page.getByRole('form', { name: 'Embedding model settings' });
    await expect(llm.locator('#llm-provider option[value="nvidia"]')).toHaveCount(0);
    await expect(embeddings.locator('#embedding-provider option[value="nvidia"]')).toHaveCount(1);
    await expect(embeddings.locator('#embedding-provider option[value="anthropic"]')).toHaveCount(0);
    await expect(embeddings.locator('#embedding-provider option[value="openrouter"]')).toHaveCount(0);
    await expect(llm.locator('#llm-provider option[value="mock"]')).toHaveText('Mock (offline demo)');

    await llm.locator('#llm-provider').selectOption('custom');
    await llm.locator('#llm-base-url').fill('https://first.example.test/v1');
    await llm.locator('#llm-consent').check();
    await llm.locator('#llm-api-key').fill('synthetic-first-destination-key');
    await llm.locator('#llm-base-url').fill('https://second.example.test/v1');
    await expect(llm.locator('#llm-consent')).not.toBeChecked();
    await expect(llm.locator('#llm-api-key')).toHaveValue('');
  });

  test('renders section anchors and handles independent settings and health failures', async ({ page }) => {
    // 1. Settings fails while System health stays available
    await page.route('**/api/v1/settings', (route) => route.fulfill({ status: 503 }));
    await page.goto('/settings');
    const nav = page.getByRole('navigation', { name: 'Settings sections' });
    await expect(nav.getByRole('link', { name: 'Language model' })).toHaveAttribute('href', '#language-model');
    await expect(nav.getByRole('link', { name: 'Embedding model' })).toHaveAttribute('href', '#embedding-model');
    await expect(nav.getByRole('link', { name: 'System health' })).toHaveAttribute('href', '#system-health');
    await expect(page.getByText('Settings are unavailable.')).toBeVisible();
    const systemHealth = page.getByRole('region', { name: 'System health', exact: true });
    await expect(systemHealth.getByText('Database connected')).toBeVisible();
    await page.unroute('**/api/v1/settings');
    await page.getByRole('button', { name: 'Retry settings' }).click();
    await expect(page.getByText('Not configured')).toHaveCount(2);

    // 2. Health fails while provider settings remain loaded, then retries without reloading settings
    let settingsReloads = 0;
    await page.route('**/api/v1/settings', (route) => {
      settingsReloads += 1;
      return route.continue();
    });
    await page.route('**/api/v1/health', (route) => route.fulfill({ status: 503 }));
    await systemHealth.getByRole('button', { name: 'Check connection' }).click();
    await expect(systemHealth.getByText('Connection unavailable')).toBeVisible();
    await expect(page.getByRole('region', { name: 'Language model', exact: true })).toBeVisible();

    await page.unroute('**/api/v1/health');
    await systemHealth.getByRole('button', { name: 'Check connection' }).click();
    await expect(systemHealth.getByText('Database connected')).toBeVisible();
    expect(settingsReloads).toBe(0);
    await page.unroute('**/api/v1/settings');
  });

  test('shows neutral pending connection state, scrolls to cold hashes, and confirms embedding reindex', async ({ page }) => {
    // 1. Pending 'Checking connection…' state on cold load and on retry after failure without danger styling
    let releaseFirstHealth!: () => void;
    let releaseSecondHealth!: () => void;
    let healthAttempt = 0;
    let phase: 'initial-fail' | 'manual-retry' = 'initial-fail';
    await page.route('**/api/v1/health', async (route) => {
      healthAttempt += 1;
      if (phase === 'initial-fail') {
        if (healthAttempt === 1) {
          await new Promise<void>((resolve) => { releaseFirstHealth = resolve; });
        }
        return route.fulfill({ status: 503 });
      }
      await new Promise<void>((resolve) => { releaseSecondHealth = resolve; });
      return route.continue();
    });

    await page.setViewportSize({ width: 1280, height: 560 });
    await page.goto('/settings#system-health');
    const systemHealth = page.getByRole('region', { name: 'System health', exact: true });
    const status = systemHealth.getByRole('status', { name: 'Database status' });
    const workerStatus = systemHealth.getByRole('status', { name: 'Background worker status' });
    await expect(status).toContainText('Checking connection…');
    await expect(status).not.toHaveClass(/text-danger/);
    releaseFirstHealth();

    await expect(status).toContainText('Connection unavailable', { timeout: 15_000 });
    await expect(systemHealth.getByRole('alert')).toContainText('Database health check failed.');
    phase = 'manual-retry';
    await systemHealth.getByRole('button', { name: 'Check connection' }).click();
    await expect(status).toContainText('Checking connection…');
    await expect(status).not.toHaveClass(/text-danger/);
    await expect(systemHealth.getByRole('alert')).toHaveCount(0);
    releaseSecondHealth();
    await expect(status).toContainText('Database connected');
    await expect(workerStatus).toContainText(/Worker active|Worker unavailable/);
    await page.unroute('**/api/v1/health');

    // Cold hash scroll brings #system-health into the viewport even after settings mount
    const healthMetrics = await systemHealth.evaluate((el) => {
      const rect = el.getBoundingClientRect();
      return { top: rect.top, bottom: rect.bottom, scrollY: window.scrollY };
    });
    expect(healthMetrics.scrollY).toBeGreaterThan(200);
    expect(healthMetrics.top).toBeGreaterThanOrEqual(0);
    expect(healthMetrics.bottom).toBeLessThanOrEqual(560);

    // Worker outage notice renders cleanly alongside database status without colliding
    await page.route('**/api/v1/health/worker', (route) => route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({
        worker: 'unavailable',
        last_seen_at: '2026-11-27T12:00:00Z',
        queued_jobs: 2,
        oldest_queued_at: '2026-11-27T11:55:00Z',
        oldest_queued_age_seconds: 300,
      }),
    }));
    await systemHealth.getByRole('button', { name: 'Check connection' }).click();
    await expect(workerStatus).toContainText('Worker unavailable');
    await expect(systemHealth.getByRole('status', { name: 'Background worker notice' })).toContainText('2 queued jobs waiting');
    await page.unroute('**/api/v1/health/worker');

    // Cold hash scroll to #embedding-model lands near the top under the sticky bar
    await page.goto('/settings#embedding-model');
    await expect(page.getByRole('region', { name: 'Embedding model', exact: true })).toBeVisible();
    const embedTop = await page.getByRole('region', { name: 'Embedding model', exact: true }).evaluate((el) => el.getBoundingClientRect().top);
    expect(embedTop).toBeGreaterThanOrEqual(50);
    expect(embedTop).toBeLessThan(150);

    // 2. Reindex confirmation modal when switching embedding model with an approved profile
    const embedding = page.getByRole('form', { name: 'Embedding model settings' });
    await embedding.locator('#embedding-provider').selectOption('mock');
    await embedding.getByLabel('Model').fill('synthetic-v1');
    await embedding.locator('#embedding-hosted').uncheck();
    await embedding.getByRole('button', { name: 'Save and activate' }).click();
    await expect(embedding.getByText('Settings saved and active.')).toBeVisible();

    await page.route('**/api/v1/settings/embedding', async (route) => {
      if (route.request().method() !== 'PUT') return route.fallback();
      const body = route.request().postDataJSON() as { confirm_reindex?: boolean };
      if (!body.confirm_reindex) {
        return route.fulfill({
          status: 409,
          json: {
            error: {
              code: 'reindex_confirmation_required',
              message: 'Reindex required',
              details: { affected_count: 1 },
            },
          },
        });
      }
      return route.continue();
    });
    await embedding.getByRole('button', { name: 'Save and activate' }).click();
    const modal = page.getByRole('dialog', { name: 'Reindexing required' });
    await expect(modal).toBeVisible();
    await expect(modal).toContainText('1 approved candidate profile');
    await modal.getByRole('button', { name: 'Confirm and reindex' }).click();
    await expect(modal).toHaveCount(0);
    await expect(embedding.getByText('Settings saved and active.')).toBeVisible();
    await page.unroute('**/api/v1/settings/embedding');

    // 3. EmbeddingStatus failed-profile warning and retry polling
    let reindexFixed = false;
    await page.route('**/api/v1/settings/reindex', (route) => {
      return route.fulfill({
        status: 200,
        json: reindexFixed
          ? { generation_id: 'gen-1', total: 2, ready: 2, pending: 0, running: 0, failed: 0 }
          : { generation_id: 'gen-1', total: 2, ready: 1, pending: 0, running: 0, failed: 1 },
      });
    });
    await page.route('**/api/v1/settings/reindex/retry', (route) => {
      reindexFixed = true;
      return route.fulfill({
        status: 200,
        json: { id: 'job-reindex-1', kind: 'profiles.reindex', status: 'queued', safe_error: null },
      });
    });
    await page.route('**/api/v1/jobs/job-reindex-1', (route) => {
      return route.fulfill({
        status: 200,
        json: { id: 'job-reindex-1', kind: 'profiles.reindex', status: 'succeeded', safe_error: null },
      });
    });
    const indexingRegion = page.getByTestId('embedding-status');
    await indexingRegion.getByRole('button', { name: 'Retry failed profiles' }).waitFor({ state: 'detached' }).catch(() => undefined);
    // Trigger reindex query refresh by reloading settings with our mocked routes
    await page.reload();
    await expect(indexingRegion.getByText('Some profiles failed to index.')).toBeVisible();
    await indexingRegion.getByRole('button', { name: 'Retry failed profiles' }).click();
    await expect(indexingRegion.getByText('2 of 2 indexed')).toBeVisible({ timeout: 10_000 });
    await page.unroute('**/api/v1/settings/reindex');
    await page.unroute('**/api/v1/settings/reindex/retry');
    await page.unroute('**/api/v1/jobs/job-reindex-1');
  });
});
