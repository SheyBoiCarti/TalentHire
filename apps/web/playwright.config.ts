import { defineConfig } from '@playwright/test';
export default defineConfig({ testDir: './tests/e2e', fullyParallel: false, workers: 1, retries: 0, use: { baseURL: process.env.PLAYWRIGHT_BASE_URL ?? 'http://web:3000', trace: 'retain-on-failure' }, reporter: 'list' });
