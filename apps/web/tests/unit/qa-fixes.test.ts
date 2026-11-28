import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { describe, expect, it } from 'vitest';
import { cvError } from '../../src/components/upload-panel';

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

  it('displays unrelated_evidence unscoreable reason in ProfileReview (TH-02)', () => {
    const reviewSrc = readFileSync(resolve(process.cwd(), 'src/components/profile-review.tsx'), 'utf8');
    expect(reviewSrc).toContain('unrelated_evidence:');
    expect(reviewSrc).toContain('(shared excerpt)');
  });
});
