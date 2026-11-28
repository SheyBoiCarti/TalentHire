import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { describe, expect, it } from 'vitest';
import { ApiError } from '../../src/lib/api';
import { cvError, getOrCreateOverrideBatchId, isUncertainUploadFailure } from '../../src/components/upload-panel';

describe('TH-01 cvError separates provider errors from file/parser errors', () => {
  it('maps provider errors to settings/retry guidance instead of file replacement', () => {
    expect(cvError('unsupported_model')).toMatch(/AI settings/i);
    expect(cvError('unsupported_model')).not.toMatch(/choose a readable file/i);
    expect(cvError('unavailable')).toMatch(/provider.*retry/i);
    expect(cvError('rate_limited')).toMatch(/rate-limited/i);
    expect(cvError('invalid_key')).toMatch(/API key/i);
  });

  it('preserves file replacement guidance for blank/corrupted/encrypted PDFs', () => {
    expect(cvError('empty_document')).toMatch(/readable text/i);
    expect(cvError('encrypted_pdf')).toMatch(/unlocked copy/i);
    expect(cvError('corrupted_document')).toMatch(/readable copy/i);
  });

  it('explains duplicate CV uploads clearly (TH-06)', () => {
    expect(cvError('duplicate_cv')).toMatch(/already in this vacancy/i);
  });
});

describe('TH-07 and TH-02/TH-09 UI contracts', () => {
  it('uses distinct IDs for settings section anchors and model textboxes (TH-07)', () => {
    const settingsSrc = readFileSync(resolve(process.cwd(), 'src/app/settings/page.tsx'), 'utf8');
    const formSrc = readFileSync(resolve(process.cwd(), 'src/components/ai-provider-form.tsx'), 'utf8');

    expect(settingsSrc).toContain("capability === 'llm' ? 'language-model' : 'embedding-model'");
    expect(formSrc).toContain('const modelInputId = `${capability}-model-input`');
    expect(formSrc).toContain('htmlFor={modelInputId}');
    expect(formSrc).toContain('<input id={modelInputId}');
    expect(formSrc).not.toContain('id={`${capability}-model`}');
  });

  it('guards both Test connection and Save and activate with hosted consent validation (TH-09)', () => {
    const formSrc = readFileSync(resolve(process.cwd(), 'src/components/ai-provider-form.tsx'), 'utf8');
    expect(formSrc).toContain('if (!busy && validateHostedConsent()) save.mutate(false);');
    expect(formSrc).toContain('if (validateHostedConsent()) test.mutate();');
    expect(formSrc).toContain('consentInputRef.current?.focus()');
  });

  it('displays unrelated_evidence unscoreable reason and extraction_gaps in ProfileReview (TH-02, TH-L01)', () => {
    const reviewSrc = readFileSync(resolve(process.cwd(), 'src/components/profile-review.tsx'), 'utf8');
    expect(reviewSrc).toContain('unrelated_evidence:');
    expect(reviewSrc).toContain('(shared excerpt)');
    expect(reviewSrc).toContain('attr.extraction_gaps?.length');
    expect(reviewSrc).toContain('Missing source excerpt for:');
  });
});

describe('TH-R02 idempotent duplicate override retries', () => {
  it('allocates one batch ID per override receipt key and reuses it across retries until cleared', () => {
    let counter = 0;
    const createId = () => `batch-${++counter}`;
    const pending: Record<string, string> = {};

    const firstAttempt = getOrCreateOverrideBatchId(pending, 'orig-1:0', createId);
    const retryAttempt = getOrCreateOverrideBatchId(pending, 'orig-1:0', createId);
    expect(firstAttempt).toBe('batch-1');
    expect(retryAttempt).toBe('batch-1');

    // A different receipt key (newly initiated duplicate override) gets a fresh batch ID
    const secondOverride = getOrCreateOverrideBatchId(pending, 'orig-2:0', createId);
    expect(secondOverride).toBe('batch-2');

    // Once resolved/cleared, a new attempt allocates a fresh ID
    delete pending['orig-1:0'];
    const afterClear = getOrCreateOverrideBatchId(pending, 'orig-1:0', createId);
    expect(afterClear).toBe('batch-3');
  });

  it('classifies network errors and 5xx as uncertain while treating 4xx as definite', () => {
    expect(isUncertainUploadFailure(new TypeError('Failed to fetch'))).toBe(true);
    expect(isUncertainUploadFailure(new ApiError('Lost', 0, 'network_error'))).toBe(true);
    expect(isUncertainUploadFailure(new ApiError('Server error', 502, 'bad_gateway'))).toBe(true);
    expect(isUncertainUploadFailure(new ApiError('Vacancy closed', 409, 'vacancy_closed'))).toBe(false);
    expect(isUncertainUploadFailure(new ApiError('Invalid file', 422, 'invalid_file'))).toBe(false);
  });

  it('guards uploadDuplicateAnyway against overlapping clicks with overrideInFlight ref', () => {
    const uploadPanelSrc = readFileSync(resolve(process.cwd(), 'src/components/upload-panel.tsx'), 'utf8');
    expect(uploadPanelSrc).toContain('if (overrideInFlight.current || allowingDuplicateKey) return;');
    expect(uploadPanelSrc).toContain('overrideInFlight.current = true;');
    expect(uploadPanelSrc).toContain('overrideInFlight.current = false;');
  });
});
