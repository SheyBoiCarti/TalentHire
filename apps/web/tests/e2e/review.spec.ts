import { expect, test } from '@playwright/test';
import { addManualApplicant, clearSettings, createVacancy } from './ranking-helpers';

test('manual review and vacancy removal preserve the candidate profile', async ({ page }) => {
  await clearSettings(page);
  const stamp = Date.now();
  const name = `Review Candidate ${stamp}`;
  await createVacancy(page, `Review workspace ${stamp}`);
  await addManualApplicant(page, name);
  await page.getByRole('button', { name: 'View all applicants' }).click();
  const open = page.getByRole('button', { name, exact: true });
  await open.focus();
  await page.keyboard.press('Enter');
  const match = page.getByRole('dialog', { name });
  await expect(match.getByText('No CV uploaded.', { exact: true })).toBeVisible();
  await page.keyboard.press('Escape');
  await expect(open).toBeFocused();
  await open.click();
  await match.getByRole('button', { name: 'Shortlist', exact: true }).click();
  await match.getByLabel('Reason for changing the shortlist').fill('Invite to an initial call');
  await match.getByRole('button', { name: 'Confirm shortlist' }).click();
  await expect(match.getByRole('button', { name: 'Shortlisted' })).toBeVisible();
  await match.getByRole('button', { name: 'Close' }).click();

  await page.getByRole('tab', { name: 'Shortlist' }).click();
  const shortlist = page.getByRole('table', { name: 'Shortlisted applicants' });
  await expect(shortlist.getByText(name)).toBeVisible();
  await expect(shortlist.getByText('Invite to an initial call')).toBeVisible();
  await shortlist.getByLabel('Applicant actions', { exact: true }).click();
  const profile = await shortlist.getByRole('link', { name: 'Candidate profile' }).getAttribute('href');
  await shortlist.getByRole('button', { name: 'Remove from this vacancy' }).click();
  await page.getByRole('dialog', { name: `Remove ${name} from this vacancy?` }).getByRole('button', { name: 'Remove from this vacancy' }).click();
  await expect(page.getByText('No shortlisted candidates yet.')).toBeVisible();
  await page.getByRole('tab', { name: 'Applicants' }).click();
  await expect(page.getByRole('table', { name: 'Applicant matches' }).getByText(name)).toHaveCount(0);
  await page.getByRole('button', { name: 'Add a candidate manually', exact: true }).click();
  await expect(page.getByRole('option', { name, exact: true })).toHaveCount(1);
  await page.keyboard.press('Escape');

  await page.goto(profile!);
  await expect(page.getByRole('heading', { name })).toBeVisible();
  await expect(page.getByRole('region', { name: 'Profile review' })).toContainText('No profile available.');
  await expect(page.getByRole('region', { name: 'Original CVs' })).toContainText('No CV uploaded.');
  await expect(page.getByRole('region', { name: 'Linked vacancies', exact: true })).toContainText('No linked vacancies.');

  // Permanent deletion is a separate operation and removes the preserved profile.
  const deletion = page.getByRole('region', { name: 'Candidate removal' });
  const candidatePath = new URL(page.url()).pathname;
  page.once('dialog', (dialog) => dialog.accept());
  await deletion.getByRole('button', { name: 'Permanently delete candidate' }).click();
  await expect(page).toHaveURL(/\/vacancies\//, { timeout: 20_000 });
  const missing = await page.request.get(`/api/v1${candidatePath}`);
  expect(missing.status()).toBe(404);
});
