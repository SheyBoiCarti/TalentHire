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
    await llm.locator('#llm-model').fill('synthetic-v1');
    await llm.locator('#llm-hosted').uncheck();
    await llm.getByRole('button', { name: 'Test connection' }).click();
    await expect(llm.getByText('Connection check passed.')).toBeVisible();
    await expect(language.getByText('Not configured')).toBeVisible();
    await llm.getByRole('button', { name: 'Save and activate' }).click();
    await expect(llm.getByText('Settings saved and active.')).toBeVisible();

    const embedding = page.getByRole('form', { name: 'Embedding model settings' });
    await embedding.locator('#embedding-provider').selectOption('mock');
    await embedding.locator('#embedding-model').fill('synthetic-v1');
    await embedding.locator('#embedding-hosted').uncheck();
    await embedding.getByRole('button', { name: 'Save and activate' }).click();
    await expect(embedding.getByText('Settings saved and active.')).toBeVisible();
    await expect(page.getByText('Settings saved and active.')).toHaveCount(2);

    await expect(page.getByText(/Active · revision \d+/)).toHaveCount(2);
    await expect(page.getByText('· key stored', { exact: false })).toHaveCount(0);
    await expect(page.getByText(/no key stored/i)).toHaveCount(2);
    // No account features exist anywhere in the local application.
    await expect(page.getByText(/sign in|log in|register/i)).toHaveCount(0);
    await expect(indexing.getByRole('region', { name: 'Indexing status' })).toBeVisible();

    page.once('dialog', (dialog) => dialog.accept());
    await llm.getByRole('button', { name: 'Clear configuration' }).click();
    await expect(llm.getByText('Configuration cleared.')).toBeVisible();
    await expect(language.getByText('Not configured')).toBeVisible();
    await expect(indexing.getByText(/Active · revision/)).toBeVisible();
  });

  test('a failed connection check never activates configuration', async ({ page }) => {
    await page.goto('/settings');
    const llm = page.getByRole('form', { name: 'Language model settings' });
    await llm.locator('#llm-provider').selectOption('custom');
    await llm.locator('#llm-model').fill('synthetic-model');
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
    await expect(llm.locator('#llm-provider option[value="mock"]')).toHaveText('Mock');

    await llm.locator('#llm-provider').selectOption('custom');
    await llm.locator('#llm-base-url').fill('https://first.example.test/v1');
    await llm.locator('#llm-consent').check();
    await llm.locator('#llm-api-key').fill('synthetic-first-destination-key');
    await llm.locator('#llm-base-url').fill('https://second.example.test/v1');
    await expect(llm.locator('#llm-consent')).not.toBeChecked();
    await expect(llm.locator('#llm-api-key')).toHaveValue('');
  });
});
