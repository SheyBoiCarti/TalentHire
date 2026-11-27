const { chromium, expect } = require('@playwright/test');
const { mkdirSync, readFileSync, writeFileSync } = require('node:fs');
const path = require('node:path');

const baseURL = process.env.PLAYWRIGHT_BASE_URL || 'http://web:3000';
const out = process.env.QA_OUTPUT || '/artifacts/evidence';
const fixtureDir = process.env.QA_FIXTURES || '/fixtures';
const live = process.env.QA_LIVE === '1';
const liveReviewPath = process.env.QA_LIVE_REVIEW_PATH;
const tag = new Date().toISOString().slice(11, 23);
const observations = [];
const browserErrors = [];
const httpErrors = [];
const wire = [];
let browser;
let page;

const report = (name, facts = {}) => {
  observations.push({ name, ...facts });
  console.log(JSON.stringify({ name, ...facts }));
};
const screenshot = (name, p = page) => p.screenshot({ path: path.join(out, name + '.png'), animations: 'disabled' });
const button = (p, name) => p.getByRole('button', { name, exact: true });
const receipts = (p) => p.getByRole('list', { name: 'Upload receipts list' });
const receipt = (p, filename) => receipts(p).getByRole('listitem').filter({ hasText: filename });
const approved = (p) => p.getByRole('table', { name: 'Approved criteria' });
const applicantRows = (p, name) => p.getByRole('region', { name: 'Applicant workspace' }).getByRole('row').filter({ hasText: name });
const ranked = (p) => p.getByRole('table', { name: 'Current ranked applicants' });
const description = (p) => p.getByRole('textbox', { name: 'Description', exact: true });
const fixture = (filename, mimeType = 'application/pdf') => ({
  name: filename,
  mimeType,
  buffer: readFileSync(path.join(fixtureDir, filename)),
});

function monitor(p) {
  p.on('pageerror', (error) => browserErrors.push(error.message));
  p.on('response', (response) => {
    if (response.status() >= 400 && response.url().includes('/api/v1/')) {
      httpErrors.push({ method: response.request().method(), path: new URL(response.url()).pathname, status: response.status() });
    }
  });
}

async function vacancy(p, title, initialDescription = '') {
  await p.goto('/vacancies');
  await p.getByLabel('Vacancy title').fill(title);
  await p.getByLabel('Description (optional)').fill(initialDescription);
  await button(p, 'Create vacancy').click();
  await p.getByRole('link', { name: title, exact: true }).click();
  await expect(p.getByRole('heading', { name: title })).toBeVisible();
  return new URL(p.url()).pathname;
}

async function setSkill(p, name, skill, index = 1) {
  await p.getByLabel(`Criterion ${index} name`).fill(name);
  await p.getByLabel(`Criterion ${index} skill`).fill(skill);
}

async function manualJourney(context) {
  await page.goto('/');
  await expect(page.getByText('Database connected', { exact: true })).toBeVisible();
  await button(page, 'Check connection').click();
  await expect(page.getByText('Database connected', { exact: true })).toBeVisible();
  await page.getByRole('link', { name: 'Open vacancies', exact: true }).click();
  await expect(page.getByText(/No vacancies yet/)).toBeVisible();
  const main = await vacancy(page, `Manual QA ${tag}`, 'Original description');
  const b = await context.newPage();
  monitor(b);
  await expect(page.getByText(/Set up a language model/)).toBeVisible();
  await expect(page.getByLabel('CV files')).toBeDisabled();
  await expect(button(page, 'Upload CVs')).toBeDisabled();
  await screenshot('01-upload-prerequisite');

  await description(page).fill('Unsaved vacancy edit survives saving criteria.');
  await setSkill(page, 'Original SQL', 'SQL');
  await button(page, 'Save criteria draft').click();
  await expect(page.getByText('Draft v1', { exact: true })).toBeVisible();
  await expect(description(page)).toHaveValue('Unsaved vacancy edit survives saving criteria.');
  await screenshot('02-independent-editors');
  await button(page, 'Save description').click();
  await expect(page.getByText('Vacancy saved.', { exact: true })).toBeVisible();

  await b.goto(main);
  await b.getByLabel('Criterion 1 name').fill('Stale edit in tab B');
  await page.getByLabel('Criterion 1 name').fill('Newer saved edit in tab A');
  await button(page, 'Save criteria draft').click();
  await expect(page.getByText('Criteria draft saved.', { exact: true })).toBeVisible();
  await page.reload();
  await expect(page.getByLabel('Criterion 1 name')).toHaveValue('Newer saved edit in tab A');
  const staleApproval = b.waitForResponse((res) => res.url().endsWith('/criteria/draft/approve'));
  await button(b, 'Approve criteria').click();
  if ((await staleApproval).status() !== 409) throw new Error('Stale criteria approval was not rejected');
  await expect(b.getByText(/This vacancy changed elsewhere/)).toBeVisible();
  await expect(b.getByLabel('Criterion 1 name')).toHaveValue('Stale edit in tab B');
  await screenshot('03-stale-approval', b);
  await b.reload();
  await expect(b.getByLabel('Criterion 1 name')).toHaveValue('Newer saved edit in tab A');

  await button(page, 'Approve criteria').click();
  await expect(approved(page)).toContainText('Newer saved edit in tab A');
  await page.getByLabel('Criterion 1 strategy').selectOption('total_work_experience');
  const years = page.getByLabel('Criterion 1 years (optional)');
  const months = page.getByLabel('Criterion 1 minimum months');
  await years.fill('2.5');
  await expect(months).toHaveValue('30');
  await years.fill('2.3');
  await expect(page.getByText(/not exactly representable/)).toBeVisible();
  await expect(button(page, 'Save criteria draft')).toBeDisabled();
  await expect(button(page, 'Approve criteria')).toBeDisabled();
  await screenshot('04-invalid-duration');
  await months.fill('28');
  await expect(years).toHaveValue('');
  await page.getByLabel('Criterion 1 name').fill('Work experience');
  await button(page, 'Approve criteria').click();
  await expect(approved(page)).toContainText('28 months');

  await page.getByLabel('New candidate name').fill('Manual candidate ' + tag);
  await button(page, 'Create and attach').click();
  await expect(page.getByText('Candidate created and attached to this vacancy.')).toBeVisible();
  const manualName = 'Manual candidate ' + tag;
  const detail = button(page, `View details for ${manualName}`);
  await detail.focus();
  await detail.press('Enter');
  const dialog = page.getByRole('dialog', { name: `Evaluation details for ${manualName}` });
  await expect(dialog).toBeVisible();
  for (const key of ['Tab', 'Tab', 'Tab', 'Shift+Tab', 'Shift+Tab']) {
    await page.keyboard.press(key);
    await expect.poll(() => dialog.evaluate((element) => element.contains(document.activeElement))).toBe(true);
  }
  await expect(button(dialog, 'Save decision & note')).toBeDisabled();
  await dialog.getByLabel('Note (optional)').fill('  ');
  await expect(button(dialog, 'Save decision & note')).toBeDisabled();
  await screenshot('05-keyboard-dialog');
  await page.keyboard.press('Escape');
  await expect(dialog).toBeHidden();
  await expect(detail).toBeFocused();

  const reviewRead = /\/api\/v1\/applications\/[^/]+\/reviews$/;
  const abort = (route) => route.abort('failed');
  await page.route(reviewRead, abort);
  await detail.click();
  await expect(dialog.getByText('Could not load review history.')).toBeVisible({ timeout: 12000 });
  await dialog.getByLabel('Note (optional)').fill('Reviewed experience with documented examples.');
  await button(dialog, 'Save decision & note').click();
  await expect(dialog.getByText('Review recorded.')).toBeVisible();
  await expect(dialog.getByText('Could not load review history.')).toBeVisible({ timeout: 12000 });
  await expect(button(dialog, 'Retry history')).toBeEnabled({ timeout: 12000 });
  await screenshot('06-note-saved-history-error');
  await page.unroute(reviewRead, abort);
  await button(dialog, 'Retry history').click();
  await expect(dialog.getByText('Reviewed experience with documented examples.')).toBeVisible();
  await dialog.getByRole('radio', { name: 'Shortlist', exact: true }).check();
  await expect(button(dialog, 'Save decision & note')).toBeDisabled();
  await dialog.getByLabel('Decision reason').fill('Examples support a screening call.');
  await button(dialog, 'Save decision & note').click();
  await expect(dialog.getByText('Examples support a screening call.')).toBeVisible();
  await dialog.getByRole('radio', { name: 'Reject', exact: true }).check();
  await dialog.getByLabel('Decision reason').fill('Role scope changed.');
  await button(dialog, 'Save decision & note').click();
  await expect(dialog.getByText('Role scope changed.')).toBeVisible();
  await button(dialog, 'Close details').click();
  await expect(dialog).toBeHidden();
  await expect(applicantRows(page, manualName)).toContainText('Not shortlisted');

  await b.reload();
  await expect(b.getByLabel('New candidate name')).toBeVisible();
  page.once('dialog', (confirm) => confirm.dismiss());
  await button(page, 'Close vacancy').click();
  await expect(button(page, 'Close vacancy')).toBeEnabled();
  page.once('dialog', (confirm) => confirm.accept());
  await button(page, 'Close vacancy').click();
  await expect(button(page, 'Reopen vacancy')).toBeVisible();
  await expect(button(page, 'Upload CVs')).toBeDisabled();
  await expect(page.getByText('AI settings are not fully configured.', { exact: false })).toHaveCount(0);
  const orphan = 'Closed-vacancy candidate ' + tag;
  await b.getByLabel('New candidate name').fill(orphan);
  await button(b, 'Create and attach').click();
  await expect(b.getByText('Closed vacancies cannot accept applications')).toBeVisible();
  const other = await vacancy(b, 'Second vacancy ' + tag);
  await expect(b.getByLabel('Candidate', { exact: true }).locator('option')).toHaveText([manualName]);
  await button(b, 'Attach candidate').click();
  await expect(b.getByRole('list', { name: 'Attached candidates' })).toContainText(manualName);
  await b.goto('/vacancies');
  await expect(b.getByRole('listitem').filter({ hasText: 'Manual QA ' + tag })).toContainText('Closed');
  await b.goto(main);
  await button(b, 'Reopen vacancy').click();
  await expect(button(b, 'Close vacancy')).toBeVisible();
  await expect(b.getByLabel('New candidate name')).toBeEnabled();
  await screenshot('07-reopened-vacancy', b);

  const missing = '00000000-0000-4000-8000-000000000000';
  await b.goto(`/vacancies/${missing}`);
  await expect(b.getByText(/This vacancy is unavailable/)).toBeVisible();
  await expect(b.getByText(/Loading the local vacancy/)).toHaveCount(0);
  await b.goto(`/candidates/${missing}`);
  await expect(b.getByText(/Candidate not found or unavailable/)).toBeVisible();
  await expect(b.getByText('Loading candidate record…')).toHaveCount(0);
  await expect(b.getByRole('link', { name: 'Back to vacancies', exact: true })).toHaveAttribute('href', '/vacancies');
  await b.close();
  report('Manual recruiting, two tabs, duration, lifecycle, navigation and keyboard review passed', { fixes: ['TH-02', 'TH-03', 'TH-04', 'TH-08', 'TH-13', 'TH-15', 'TH-17', 'TH-19', 'TH-20', 'TH-21'] });
  return other;
}

async function typedCriteriaJourney() {
  const url = await vacancy(page, 'Typed criteria QA ' + tag, 'Test the range of criteria forms.');
  const configs = [
    { strategy: 'skill_presence', name: 'SQL basics', field: 'skill', value: 'SQL' },
    { strategy: 'skill_context', name: 'Python services', field: 'skill', value: 'Python' },
    { strategy: 'qualification', name: 'Computer science degree', field: 'accepted names', value: 'Computer Science, Software Engineering' },
    { strategy: 'certification', name: 'Cloud credential', field: 'accepted names', value: 'Cloud Practitioner' },
    { strategy: 'total_work_experience', name: 'Overall experience' },
    { strategy: 'role_relevant_experience', name: 'Backend experience', field: 'accepted roles', value: 'Backend Engineer' },
    { strategy: 'industry_specific_experience', name: 'Logistics experience', field: 'accepted industries', value: 'Logistics' },
    { strategy: 'skill_specific_experience', name: 'Go experience', field: 'skill', value: 'Go' },
  ];
  for (const [index, config] of configs.entries()) {
    if (index) await button(page, 'Add criterion').click();
    const label = 'Criterion ' + (index + 1);
    await page.getByLabel(label + ' name', { exact: true }).fill(config.name);
    await page.getByLabel(label + ' strategy', { exact: true }).selectOption(config.strategy);
    if (config.field) await page.getByLabel(label + ' ' + config.field, { exact: true }).fill(config.value);
    if (index > 3) {
      const row = page.getByRole('group', { name: label, exact: true });
      await row.getByLabel('Part-time', { exact: true }).check();
      await row.getByLabel(label + ' minimum months', { exact: true }).fill('18');
    }
    if (index === 7) {
      await page.getByLabel(label + ' priority', { exact: true }).selectOption('optional');
      await expect(page.getByLabel(label + ' weight', { exact: true })).toBeDisabled();
    }
  }
  await expect(button(page, 'Approve criteria')).toBeDisabled();
  for (let index = 1; index <= 7; index++) {
    await page.getByLabel('Criterion ' + index + ' weight', { exact: true }).fill(index === 7 ? '10' : '15');
  }
  await page.getByLabel('Criterion 2 priority').selectOption('preferred');
  await button(page, 'Save criteria draft').click();
  await expect(page.getByText('Draft v1', { exact: true })).toBeVisible();
  await button(page, 'Approve criteria').click();
  await expect(approved(page).getByRole('row')).toHaveCount(9);
  await page.goto(url);
  for (const config of configs) await expect(approved(page).getByRole('cell', { name: config.name, exact: true })).toBeVisible();
  await expect(approved(page)).toContainText('Go');
  await expect(approved(page)).toContainText('18 months');
  report('All eight criterion strategies, weight rules, draft and approved snapshot passed');
}

async function settingsJourney() {
  await page.goto('/settings');
  const llm = page.getByRole('form', { name: 'Language model settings' });
  const embedding = page.getByRole('form', { name: 'Embedding model settings' });
  await llm.getByLabel('Provider', { exact: true }).selectOption('custom');
  await llm.locator('#llm-base-url').fill('https://first.example.test/v1');
  await llm.locator('#llm-consent').check();
  await llm.locator('#llm-api-key').fill('synthetic-credential');
  await llm.locator('#llm-base-url').fill('https://second.example.test/v1');
  await expect(llm.locator('#llm-consent')).not.toBeChecked();
  await expect(llm.locator('#llm-api-key')).toHaveValue('');
  await llm.locator('#llm-base-url').fill('http://localhost:9/v1');
  await llm.getByLabel('Model', { exact: true }).fill('synthetic');
  await llm.locator('#llm-hosted').uncheck();
  await button(llm, 'Test connection').click();
  await expect(llm.getByText(/Connection check failed/)).toBeVisible();
  await llm.getByLabel('Provider', { exact: true }).selectOption('mock');
  await button(llm, 'Test connection').click();
  await expect(llm.getByText(/Connection check passed/)).toBeVisible();
  await button(llm, 'Save and activate').click();
  await expect(llm.getByText('Settings saved and active.')).toBeVisible();
  await expect(page.getByText('Not configured', { exact: true })).toHaveCount(1);
  page.once('dialog', (confirm) => confirm.accept());
  await button(llm, 'Clear configuration').click();
  await expect(llm.getByText('Configuration cleared.')).toBeVisible();
  await expect(llm.getByLabel('Provider', { exact: true })).toHaveValue('openai');
  await expect(llm.getByLabel('Model', { exact: true })).toHaveValue('');
  await expect(page.getByText('Not configured', { exact: true })).toHaveCount(2);
  await screenshot('08-cleared-settings');
  for (const form of [llm, embedding]) {
    await form.getByLabel('Provider', { exact: true }).selectOption('mock');
    await button(form, 'Save and activate').click();
    await expect(form.getByText('Settings saved and active.')).toBeVisible();
  }
  await page.reload();
  await expect(page.getByText('mock · synthetic-v1 · no key stored', { exact: true })).toHaveCount(2);
  report('Independent settings, consent, probes, clear and persistence passed', { fixes: ['TH-16'] });
}

async function suggestionAndUploads(context) {
  const url = await vacancy(page, 'SQL to Python ' + tag, 'Require SQL.');
  await button(page, 'Suggest Criteria from Description').click();
  await expect(page.getByText('Suggestions ready')).toBeVisible({ timeout: 30000 });
  await button(page, 'Use suggestions').click();
  await expect(page.getByLabel('Criterion 1 skill')).toHaveValue('SQL');
  await description(page).fill('Python knowledge is required.');
  await button(page, 'Save description').click();
  await expect(page.getByText('Suggestions outdated')).toBeVisible();
  await expect(button(page, 'Use suggestions')).toBeDisabled();
  await expect(button(page, 'Copy to Editor')).toBeDisabled();
  await expect(button(page, 'Approve criteria')).toBeDisabled();
  await button(page, 'Remove outdated suggestions').click();
  await screenshot('09-stale-suggestions');
  await page.reload();
  await expect(button(page, 'Use suggestions')).toBeDisabled();
  await button(page, 'Suggest Criteria from Description').click();
  await expect(page.getByText('Suggestions ready')).toBeVisible({ timeout: 30000 });
  await button(page, 'Use suggestions').click();
  await expect(page.getByLabel('Criterion 1 skill')).toHaveValue('Python');
  await page.getByLabel('Weight', { exact: true }).fill('100');
  await button(page, 'Approve criteria').click();
  await expect(approved(page)).toContainText('Python');

  const valid = fixture('synthetic-sql.pdf');
  const bad = { name: 'unapproved.txt', mimeType: 'text/plain', buffer: Buffer.from('synthetic invalid CV') };
  await page.getByLabel('CV files').setInputFiles([valid, bad]);
  const uploadRoute = new RegExp('/api/v1' + url + '/uploads\\?batch_id=');
  let committed;
  await page.route(uploadRoute, async (route) => {
    const response = await route.fetch();
    committed = await response.json();
    wire.push({ event: 'First upload committed before response dropped', status: response.status(), batch: new URL(route.request().url()).searchParams.get('batch_id') });
    await route.abort('failed');
  }, { times: 1 });
  await button(page, 'Upload CVs').click();
  await expect(page.getByText(/upload response was lost/)).toBeVisible();
  await expect(receipt(page, 'unapproved.txt')).toContainText('Only bundled synthetic demo CVs are accepted');
  const retried = page.waitForResponse((res) => res.request().method() === 'POST' && uploadRoute.test(res.url()));
  await button(page, 'Upload CVs').click();
  const retriedResponse = await retried;
  expect(await retriedResponse.json()).toEqual(committed);
  wire.push({ event: 'Retried upload', status: retriedResponse.status(), batch: new URL(retriedResponse.url()).searchParams.get('batch_id') });
  await expect(page.getByRole('list', { name: 'Attached candidates' }).getByRole('listitem')).toHaveCount(1);
  await expect(receipt(page, 'synthetic-sql.pdf')).toContainText('Extract: succeeded', { timeout: 30000 });
  await screenshot('10-stored-mixed-batch-receipts');
  await receipt(page, 'synthetic-sql.pdf').getByRole('link', { name: 'View candidate' }).click();
  await expect(page.getByRole('link', { name: 'Back to vacancy', exact: true })).toHaveAttribute('href', url);
  const candidateUrl = new URL(page.url()).pathname;
  await page.getByRole('link', { name: 'Back to vacancy', exact: true }).click();
  await expect(receipt(page, 'unapproved.txt')).toBeVisible();
  await page.reload();
  await expect(receipt(page, 'unapproved.txt')).toBeVisible();

  const recovery = await context.newPage();
  monitor(recovery);
  const id = candidateUrl.split('/').at(-1);
  const profileRead = new RegExp('/api/v1/profiles/' + id + '$');
  const abortRead = (route) => route.abort('failed');
  await recovery.route(profileRead, abortRead);
  await recovery.goto(url);
  await receipt(recovery, 'synthetic-sql.pdf').getByRole('link', { name: 'Review profile' }).click();
  await expect(recovery.getByText('Could not load the candidate profile.')).toBeVisible();
  await expect(recovery.getByText('No profile available')).toHaveCount(0);
  await screenshot('11-profile-load-recovery', recovery);
  await recovery.unroute(profileRead, abortRead);
  await button(recovery, 'Retry loading profile').click();
  await expect(recovery.getByText('Built SQL reports.', { exact: false }).first()).toBeVisible();
  await recovery.getByLabel('Candidate display name').fill('Verified SQL ' + tag);
  await recovery.getByLabel('Reason for correction').fill('Verified the spelling against the CV.');
  await expect(button(recovery, 'Approve profile')).toBeDisabled();
  await expect(recovery.getByText('Save your profile changes as a draft before approving.')).toBeVisible();
  await screenshot('12-unsaved-profile-name', recovery);
  await recovery.getByLabel('Confirm SQL claim').check();
  await button(recovery, 'Save Review as Draft').click();
  await expect(button(recovery, 'Approve profile')).toBeEnabled();
  await button(recovery, 'Approve profile').click();
  await expect(recovery.getByText('Profile approved and made immutable.')).toBeVisible();
  await recovery.reload();
  await expect(recovery.getByRole('heading', { name: 'Verified SQL ' + tag, exact: true, level: 1 })).toBeVisible();
  await recovery.getByRole('link', { name: 'Back to vacancy', exact: true }).click();
  await expect(applicantRows(recovery, 'Verified SQL ' + tag)).toContainText('Index ready', { timeout: 30000 });

  const listPath = new RegExp('/api/v1' + url + '/applications$');
  const injectFailure = async (route) => {
    const response = await route.fetch();
    const data = await response.json();
    data.items[0].index_status = 'failed';
    await route.fulfill({ response, json: data });
  };
  await recovery.route(listPath, injectFailure);
  await recovery.reload();
  await expect(button(recovery, 'Retry indexing')).toBeVisible();
  await recovery.unroute(listPath, injectFailure);
  const retry = recovery.waitForResponse((res) => res.url().endsWith('/settings/reindex/retry') && res.request().method() === 'POST');
  await button(recovery, 'Retry indexing').click();
  const retriedIndex = await retry;
  expect(retriedIndex.status()).toBe(202);
  const retryJob = await retriedIndex.json();
  await expect.poll(async () => (await (await recovery.request.get('/api/v1/jobs/' + retryJob.id)).json()).status, { timeout: 30000 }).toBe('succeeded');
  await expect(applicantRows(recovery, 'Verified SQL ' + tag)).toContainText('Index ready');
  await expect(button(applicantRows(recovery, 'Verified SQL ' + tag), 'Evaluate')).toBeEnabled();
  await button(applicantRows(recovery, 'Verified SQL ' + tag), 'Evaluate').click();
  await expect(ranked(recovery)).toContainText('Verified SQL ' + tag, { timeout: 30000 });
  await button(applicantRows(recovery, 'Verified SQL ' + tag), 'View evaluation').click();
  const mismatch = recovery.getByRole('dialog');
  await expect(mismatch.getByText(/Similarity search excerpts for manual review/)).toBeVisible();
  await expect(mismatch.getByText(/may be unrelated to this criterion and earned no points/)).toBeVisible();
  await screenshot('13-semantic-review-label', recovery);
  await recovery.keyboard.press('Escape');

  await page.reload();
  await page.getByLabel('CV files').setInputFiles(valid);
  await button(page, 'Upload CVs').click();
  await expect(receipts(page).getByText('synthetic-sql.pdf', { exact: true })).toHaveCount(2);
  await expect(page.getByRole('list', { name: 'Attached candidates' }).getByRole('listitem')).toHaveCount(2);

  await recovery.goto(candidateUrl + '?vacancy_id=' + url.split('/').at(-1));
  recovery.once('dialog', (confirm) => confirm.accept());
  await button(recovery, 'Remove candidate').click();
  await expect(recovery).toHaveURL(new RegExp(url + '$'), { timeout: 30000 });
  await expect(receipts(recovery).getByText('synthetic-sql.pdf', { exact: true })).toHaveCount(1);
  await expect(receipt(recovery, 'unapproved.txt')).toBeVisible();
  await recovery.goto(candidateUrl);
  await expect(recovery.getByText('Candidate not found or unavailable.')).toBeVisible();
  await expect(recovery.getByText('Loading candidate record…')).toHaveCount(0);
  await recovery.close();
  report('Suggestion freshness, receipt persistence, safe retry, profile recovery and deletion passed', {
    fixes: ['TH-05', 'TH-06', 'TH-07', 'TH-09', 'TH-10', 'TH-11', 'TH-14', 'TH-20', 'LIVE-03'],
  });
}

async function approveClaims(p, name, requiredExcerpt) {
  const profile = p.getByLabel('Profile Review', { exact: true });
  await expect(profile.getByText(requiredExcerpt, { exact: false }).first()).toBeVisible({ timeout: 90000 });
  const download = p.getByRole('link', { name: /original|download/i }).first();
  if (await download.count()) {
    const response = await p.request.get(await download.getAttribute('href'));
    expect(response.status()).toBe(200);
    expect((await response.body()).length).toBeGreaterThan(100);
  }
  const checks = profile.getByRole('checkbox');
  expect(await checks.count()).toBeGreaterThan(0);
  for (const checkbox of await checks.all()) await checkbox.check();
  await p.getByLabel('Reason for correction').fill('Checked candidate claims against the bundled synthetic CV.');
  await button(p, 'Save Review as Draft').click();
  await expect(p.getByText('Corrected draft profile created.')).toBeVisible();
  await button(p, 'Approve profile').click();
  await expect(p.getByText('Profile approved and made immutable.')).toBeVisible();
  const candidateId = new URL(p.url()).pathname.split('/').at(-1);
  const source = await p.request.get('/api/v1/profiles/' + candidateId);
  expect(source.status()).toBe(200);
  const result = await source.json();
  const grounded = result.attributes.filter((attr) => attr.confirmed && attr.scoreable);
  expect(grounded.length).toBeGreaterThan(0);
  report('Profile approved with confirmed scoreable evidence', {
    candidate: name, profile: result.id,
    attributes: grounded.map((attr) => ({ kind: attr.kind, name: attr.facts.name, claim: attr.claim_context, excerpts: attr.evidence.map((e) => e.excerpt) })),
  });
  await p.getByRole('link', { name: 'Back to vacancy', exact: true }).click();
}

async function demoJourney(context, largeUrl) {
  await page.goto('/');
  await button(page, 'Open Software Engineer demo').click();
  await expect(page.getByRole('heading', { name: 'Software Engineer', exact: true })).toBeVisible();
  const demoUrl = new URL(page.url()).pathname;
  await expect(description(page)).toHaveValue(/Alder Harbor/);
  await button(page, 'Approve criteria').click();
  await expect(approved(page).getByRole('row')).toHaveCount(4);

  const demo = [
    { name: 'Mira Chen', source: 'I built Python services that reconcile stock across three warehouses.', reason: 'individual_contribution' },
    { name: 'Noah Patel', source: 'Skills: automated testing.', reason: 'claim_without_context' },
    { name: 'Elena Ruiz', source: 'Our team delivered REST APIs for shipping quotes; my contribution is unspecified.', reason: 'ambiguous_responsibility' },
  ];

  const files = [];
  for (const entry of demo) {
    const filename = entry.name + '.pdf';
    const link = page.getByRole('link', { name: filename, exact: true });
    const pending = page.waitForEvent('download');
    await link.click();
    const downloaded = await pending;
    expect(downloaded.suggestedFilename()).toBe(filename);
    files.push({ name: filename, mimeType: 'application/pdf', buffer: readFileSync(await downloaded.path()) });
  }
  await page.getByLabel('CV files').setInputFiles(files);
  await button(page, 'Upload CVs').click();
  await expect(page.getByText('Extract: succeeded')).toHaveCount(3, { timeout: 30000 });
  for (const entry of demo) {
    await receipt(page, entry.name + '.pdf').getByRole('link', { name: 'Review profile' }).click();
    await approveClaims(page, entry.name, entry.source);
  }

  await expect(page.getByText('Index ready', { exact: true })).toHaveCount(3, { timeout: 45000 });
  const workspace = page.getByRole('region', { name: 'Applicant workspace' });
  await workspace.getByLabel('Select all in Unassessed').check();
  await button(workspace, 'Evaluate selected (3)').click();
  await expect(ranked(page).getByRole('row')).toHaveCount(4, { timeout: 45000 });
  for (const [index, entry] of demo.entries()) {
    const row = ranked(page).getByRole('row').nth(index + 1);
    await expect(row).toContainText(entry.name);
    await expect(row).toContainText('Completed');
    await expect(row).not.toContainText('Job queued');
    await button(row, 'View evaluation').click();
    const modal = page.getByRole('dialog');
    await expect(modal.getByText(entry.reason, { exact: true }).first()).toBeVisible();
    await expect(modal.getByText(entry.source, { exact: true })).toBeVisible();
    if (index === 0) {
      const sourceLink = modal.getByRole('link', { name: 'Original Document' });
      const pending = page.waitForEvent('download');
      await sourceLink.click();
      const downloaded = await pending;
      expect(downloaded.suggestedFilename()).toBe(entry.name + '.pdf');
      expect(readFileSync(await downloaded.path()).equals(files[index].buffer)).toBe(true);
    }
    await page.keyboard.press('Escape');
    await expect(modal).toBeHidden();
  }
  await screenshot('14-demo-ranking');
  await ranked(page).getByLabel('Select Mira Chen').check();
  await ranked(page).getByLabel('Select Noah Patel').check();
  await button(workspace, 'Compare selected (2)').click();
  const comparison = page.getByRole('dialog', { name: 'Applicant comparison' });
  await expect(comparison.getByText('Partially Supported (50 pts)')).toBeVisible();
  await screenshot('15-demo-comparison');
  await page.keyboard.press('Escape');
  await expect(comparison).toBeHidden();

  await page.getByLabel('Criterion 1 name').fill('Updated Python requirement');
  await button(page, 'Approve criteria').click();
  await expect(approved(page)).toContainText('Updated Python requirement');
  const history = page.getByRole('table', { name: 'Historical and stale applicants' });
  await expect(history.getByRole('row')).toHaveCount(4, { timeout: 20000 });
  await button(workspace, 'Compare selected (2)').click();
  await expect(comparison.getByText(/Comparison Refused/)).toBeVisible();
  await page.keyboard.press('Escape');
  await expect(comparison).toBeHidden();
  await button(applicantRows(page, 'Mira Chen'), 'View evaluation').click();
  await expect(page.getByRole('dialog').getByText(/Evaluation is historical\/stale/)).toBeVisible();
  await expect(page.getByRole('dialog').getByText(demo[0].source, { exact: true })).toBeVisible();
  await screenshot('16-historical-evaluation');
  await page.keyboard.press('Escape');
  await button(applicantRows(page, 'Mira Chen'), 'Evaluate').click();
  await expect(ranked(page)).toContainText('Mira Chen', { timeout: 45000 });

  // Seed the supported paginated boundary, then exercise selection entirely in the browser.
  for (let i = 0; i < 100; i++) {
    const response = await page.request.post('/api/v1' + largeUrl + '/applications/new-candidate', {
      data: { display_name: `Volume candidate ${String(i).padStart(3, '0')} ${tag}` },
    });
    expect(response.status()).toBe(201);
  }
  await page.goto(largeUrl);
  const table = page.getByRole('table', { name: 'Unassessed applicants' });
  await expect(table.getByRole('row')).toHaveCount(102);
  const all = table.getByRole('checkbox', { name: 'Select all in Unassessed' });
  await all.click();
  await expect(all).toHaveJSProperty('indeterminate', true);
  await expect(table.locator('tbody input:checked')).toHaveCount(100);
  await expect(workspace.getByText('101 total applicant(s) attached · 100 selected (max 100)')).toBeVisible();
  await screenshot('17-selection-cap');
  await all.click();
  await expect(table.locator('tbody input:checked')).toHaveCount(0);
  await expect(all).toHaveJSProperty('indeterminate', false);
  await table.getByRole('checkbox').nth(1).check();
  await button(workspace, 'Clear selection').click();
  await expect(table.locator('tbody input:checked')).toHaveCount(0);

  const mobile = await browser.newContext({ baseURL, viewport: { width: 320, height: 720 }, isMobile: true, hasTouch: true, deviceScaleFactor: 1 });
  const mobilePage = await mobile.newPage();
  monitor(mobilePage);
  const widths = [];
  for (const [name, target, waitFor] of [
    ['dashboard', '/', 'Your local hiring workspace'],
    ['settings', '/settings', 'Language and embedding models'],
    ['vacancy', demoUrl, 'Software Engineer'],
  ]) {
    await mobilePage.goto(target);
    await expect(mobilePage.getByRole('heading', { name: waitFor, exact: true })).toBeVisible();
    if (name === 'settings') await expect(mobilePage.getByRole('form', { name: 'Embedding model settings' })).toBeVisible();
    if (name === 'vacancy') await expect(mobilePage.getByRole('region', { name: 'Applicant workspace' })).toBeVisible();
    const size = await mobilePage.evaluate(() => ({
      client: document.documentElement.clientWidth,
      scroll: document.documentElement.scrollWidth,
      visual: window.visualViewport.width,
    }));
    expect(size).toEqual({ client: 320, scroll: 320, visual: 320 });
    widths.push({ page: name, ...size });
    await screenshot('18-mobile-' + name, mobilePage);
  }
  const mobileTable = mobilePage.getByRole('table', { name: 'Current ranked applicants' });
  const scrollBox = mobileTable.locator('..');
  expect(await scrollBox.evaluate((el) => el.scrollWidth > el.clientWidth)).toBe(true);
  await mobileTable.getByRole('button', { name: 'View details for Mira Chen' }).scrollIntoViewIfNeeded();
  expect(await scrollBox.evaluate((el) => el.scrollLeft)).toBeGreaterThan(0);
  await mobileTable.getByRole('button', { name: 'View details for Mira Chen' }).tap();
  const mobileDetail = mobilePage.getByRole('dialog');
  await expect(mobileDetail).toBeVisible();
  const demonstrated = await mobileDetail.getByText('Demonstrated Match', { exact: true }).boundingBox();
  const coverage = await mobileDetail.getByText('Evidence Coverage', { exact: true }).boundingBox();
  expect(demonstrated.y + demonstrated.height).toBeLessThanOrEqual(coverage.y);
  await screenshot('18-mobile-applicant-detail', mobilePage);
  await button(mobilePage.getByRole('dialog'), 'Close details').tap();
  await expect(mobilePage.getByRole('dialog')).toBeHidden();
  await mobile.close();
  report('Bundled demo, evaluation details, comparison, history, selection limit and responsive layout passed', { fixes: ['TH-12', 'TH-18', 'LIVE-04'], widths });
}

async function liveJourney() {
  await page.goto('/settings');
  const settings = await (await page.request.get('/api/v1/settings')).json();
  expect(settings.llm.ready).toBe(true);
  expect(settings.embedding.ready).toBe(true);
  expect(settings.llm.config.provider).toBe('custom');
  expect(settings.embedding.config.provider).toBe('nvidia');
  await expect(page.getByText(/key stored/)).toHaveCount(2);
  report('Live providers active on isolated stack', {
    language: settings.llm.config.model,
    embeddings: settings.embedding.config.model,
    dimension: settings.embedding.config.dimension,
    generation: settings.active_generation_id,
  });

  const liveUrl = await vacancy(page, 'Live synthetic backend QA ' + tag,
    'For this production backend role, candidates must develop Python services and write automated tests for production features. Require examples of the candidate personally doing both kinds of work.');
  await button(page, 'Suggest Criteria from Description').click();
  await expect(page.getByText('Suggestions ready')).toBeVisible({ timeout: 120000 });
  const suggestions = await (await page.request.get('/api/v1' + liveUrl + '/suggestions')).json();
  const proposals = suggestions.draft.proposals;
  report('Live proposal output', { proposals: proposals.map((p) => ({
    name: p.name, strategy: p.evaluation_strategy, skill: p.evaluation_config.skill, source: p.source.excerpt, clarifications: p.clarifications,
  })) });
  const python = proposals.find((p) => /python/i.test(p.name));
  const testing = proposals.find((p) => /test/i.test(p.name));
  expect(python).toBeTruthy();
  expect(testing).toBeTruthy();
  expect(python.evaluation_config.skill.toLowerCase()).toBe('python');
  const proposalList = page.getByRole('list', { name: 'Suggested criteria list' });
  for (const proposed of [python, testing]) {
    expect(proposed.evaluation_strategy === 'skill_context'
      || proposed.clarifications.some((item) => item.includes('Skill in context'))).toBe(true);
    await button(proposalList.getByRole('listitem').filter({ has: page.getByText(proposed.name, { exact: true }) }), 'Copy to Editor').click();
  }
  await screenshot('live-01-suggestions');
  for (const [index, proposal] of [python, testing].entries()) {
    if (proposal.evaluation_strategy === 'skill_presence') {
      await page.getByLabel(`Criterion ${index + 1} strategy`).selectOption('skill_context');
    }
    await page.getByLabel(`Criterion ${index + 1} weight`).fill('50');
  }
  await button(page, 'Approve criteria').click();
  await expect(approved(page)).toContainText('skill context');
  const files = ['Mira Chen.pdf', 'Noah Patel.pdf'].map((filename) => fixture(filename));
  await page.getByLabel('CV files').setInputFiles(files);
  await button(page, 'Upload CVs').click();
  await expect.poll(async () => {
    for (const filename of ['Mira Chen.pdf', 'Noah Patel.pdf']) {
      const item = receipt(page, filename);
      if (await item.count() && (await item.innerText()).includes('Extract: failed')) {
        throw new Error('Live extraction failed for ' + filename);
      }
    }
    return page.getByText('Extract: succeeded').count();
  }, { timeout: 210000 }).toBe(2);
  await screenshot('live-02-extraction-receipts');
  for (const candidate of [
    { name: 'Mira Chen', excerpt: 'I built Python services that reconcile stock across three warehouses.' },
    { name: 'Noah Patel', excerpt: 'Skills: automated testing.' },
  ]) {
    await receipt(page, candidate.name + '.pdf').getByRole('link', { name: 'Review profile' }).click();
    await approveClaims(page, candidate.name, candidate.excerpt);
  }
  await expect(page.getByText('Index ready', { exact: true })).toHaveCount(2, { timeout: 120000 });
  const workspace = page.getByRole('region', { name: 'Applicant workspace' });
  await workspace.getByLabel('Select all in Unassessed').check();
  const request = page.waitForResponse((res) => res.url().endsWith(liveUrl + '/evaluate'));
  await button(workspace, 'Evaluate selected (2)').click();
  const evaluation = await request;
  expect(evaluation.status()).toBe(202);
  const submitted = await evaluation.json();
  expect(submitted.map((item) => item.status)).toEqual(['queued', 'queued']);
  await expect(ranked(page).getByRole('row')).toHaveCount(3, { timeout: 150000 });
  await expect(ranked(page).getByRole('row').nth(1)).toContainText('Mira Chen');
  await expect(ranked(page)).not.toContainText('Job queued');
  await screenshot('live-03-current-ranked');

  const apps = (await (await page.request.get('/api/v1' + liveUrl + '/applications')).json()).items;
  const records = [];
  for (const candidate of ['Mira Chen', 'Noah Patel']) {
    const application = apps.find((app) => app.candidate_display_name === candidate);
    expect(application.current_evaluation.embedding_generation_id).toBe(settings.active_generation_id);
    expect(application.indexed_evidence_count).toBeGreaterThan(0);
    expect(application.latest_job.status).toBe('succeeded');
    const results = Object.values(application.current_evaluation.results);
    const testingResult = results.find((item) => item.name === testing.name);
    const pythonResult = results.find((item) => item.name === python.name);
    expect(pythonResult.reasons).not.toContain('no_evidence');
    if (candidate === 'Mira Chen') {
      expect(testingResult.reasons).toContain('individual_contribution');
      expect(pythonResult.reasons).toContain('individual_contribution');
    } else {
      expect(testingResult.reasons).toContain('claim_without_context');
    }
    records.push({
      candidate, profile: application.profile_id, indexedEvidenceCount: application.indexed_evidence_count,
      metrics: application.current_evaluation.metrics, results,
    });
    const row = ranked(page).getByRole('row').filter({ hasText: candidate });
    await button(row, 'View evaluation').click();
    const dialog = page.getByRole('dialog');
    const pythonCard = dialog.getByRole('article').filter({ has: page.getByRole('heading', { name: python.name, exact: true }) });
    if (candidate === 'Noah Patel') {
      await expect(pythonCard).toContainText('I implemented Python workers');
    } else {
      await expect(pythonCard).toContainText('I built Python services');
    }
    await screenshot('live-04-evidence-' + candidate.split(' ')[0].toLowerCase());
    await page.keyboard.press('Escape');
    await expect(dialog).toBeHidden();
  }
  await ranked(page).getByLabel('Select Mira Chen').check();
  await ranked(page).getByLabel('Select Noah Patel').check();
  await button(workspace, 'Compare selected (2)').click();
  await expect(page.getByRole('dialog').getByText('Partially Supported (50 pts)')).toBeVisible();
  await screenshot('live-05-comparison');
  await page.reload();
  await expect(ranked(page).getByRole('row').nth(1)).toContainText('Mira Chen');
  report('Live scoring, vector-backed evidence and ranking passed', { fixes: ['LIVE-01', 'LIVE-02', 'LIVE-03', 'LIVE-04'], records });

  await vacancy(page, 'Live DOCX QA ' + tag, 'SQL reporting');
  const docx = readFileSync('/tmp/qa-sample.docx');
  await page.getByLabel('CV files').setInputFiles({
    name: 'Avery Test.docx', mimeType: 'application/vnd.openxmlformats-officedocument.wordprocessingml.document', buffer: docx,
  });
  await button(page, 'Upload CVs').click();
  await expect(page.getByText('Extract: succeeded')).toBeVisible({ timeout: 120000 });
  await receipt(page, 'Avery Test.docx').getByRole('link', { name: 'Review profile' }).click();
  await expect(page.getByText(/I wrote SQL queries to validate synthetic shipping reports/).first()).toBeVisible();
  await screenshot('live-06-docx-evidence');
  report('Live DOCX upload and cited extraction passed');
}

async function liveReviewJourney() {
  for (const [name, options] of [
    ['desktop', { viewport: { width: 1440, height: 900 } }],
    ['mobile', { viewport: { width: 320, height: 720 }, isMobile: true, hasTouch: true }],
  ]) {
    const view = await browser.newContext({ baseURL, ...options });
    const review = await view.newPage();
    monitor(review);
    await review.goto(liveReviewPath);
    await expect(ranked(review).getByRole('row').nth(1)).toContainText('Mira Chen');
    await expect(ranked(review).getByRole('row').nth(2)).toContainText('Noah Patel');
    await expect(ranked(review)).not.toContainText('Job queued');
    await ranked(review).getByLabel('Select Mira Chen').check();
    await ranked(review).getByLabel('Select Noah Patel').check();
    await button(review, 'Compare selected (2)').click();
    const dialog = review.getByRole('dialog');
    await expect(dialog.getByText('Partially Supported (50 pts)')).toBeVisible();
    const first = await dialog.getByRole('heading', { name: 'Mira Chen', exact: true }).boundingBox();
    const second = await dialog.getByRole('heading', { name: 'Noah Patel', exact: true }).boundingBox();
    if (name === 'mobile') expect(first.y).toBeLessThan(second.y);
    await screenshot(name === 'mobile' ? 'live-07-mobile-comparison' : 'live-05-comparison', review);
    await review.keyboard.press('Escape');
    await expect(dialog).toBeHidden();
    await view.close();
  }
  report('The final web image displayed the saved live ranking and comparison on desktop and mobile');
}

(async () => {
  mkdirSync(out, { recursive: true });
  let failure = null;
  try {
    browser = await chromium.launch();
    const context = await browser.newContext({ baseURL, viewport: { width: 1440, height: 900 }, acceptDownloads: true });
    page = await context.newPage();
    page.setDefaultTimeout(15000);
    monitor(page);
    if (liveReviewPath) {
      await liveReviewJourney();
    } else if (live) {
      await liveJourney();
    } else {
      const largeUrl = await manualJourney(context);
      await typedCriteriaJourney();
      await settingsJourney();
      await suggestionAndUploads(context);
      await demoJourney(context, largeUrl);
    }
    expect(browserErrors).toEqual([]);
    const unexpected = httpErrors.filter((entry) => ![404, 409].includes(entry.status));
    expect(unexpected).toEqual([]);
  } catch (error) {
    failure = error.stack || String(error);
    console.error(failure);
    if (page) await screenshot(live ? 'live-failure' : 'walkthrough-failure').catch(() => {});
    process.exitCode = 1;
  } finally {
    writeFileSync(path.join(out, liveReviewPath ? 'live-render-observations.json' : live ? 'live-observations.json' : 'observations.json'),
      JSON.stringify({ run: tag, observations, wire, browserErrors, httpErrors, failure }, null, 2) + '\n');
    await browser?.close();
  }
})();
