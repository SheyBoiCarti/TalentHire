import { describe, expect, it } from 'vitest';
import {
  formatDisplayDate,
  formatDisplayDateTime,
  formatReasonCode,
  formatScoringVersion,
  formatShortDisplayDate,
  formatSourceSpan,
} from '../../src/lib/format';

describe('format helpers', () => {
  it('formats dates consistently in en-GB', () => {
    expect(formatDisplayDate('2026-11-30T10:56:15Z')).toBe('30 Nov 2026');
    expect(formatShortDisplayDate('2026-11-30T10:56:15Z')).toBe('30 Nov');
    expect(formatDisplayDateTime('2026-11-30T10:56:15Z')).toMatch(/^30 Nov 2026, \d{2}:\d{2}$/);
    expect(formatDisplayDate('not-a-date')).toBe('not-a-date');
  });

  it('formats PDF and DOCX source spans cleanly without raw offsets', () => {
    expect(formatSourceSpan('pdf:p1:b1')).toBe('Page 1');
    expect(formatSourceSpan('pdf:p12:b4')).toBe('Page 12');
    expect(formatSourceSpan('docx:p3')).toBe('Section 3');
    expect(formatSourceSpan('unknown-anchor')).toBe('CV passage');
  });

  it('humanizes evaluation reason codes and scoring versions', () => {
    expect(formatReasonCode('no_evidence')).toBe('No supporting CV evidence found');
    expect(formatReasonCode('semantic_only')).toBe('Related passage found — confirm match');
    expect(formatReasonCode('custom_fallback_code')).toBe('Custom fallback code');
    expect(formatScoringVersion('rules_v5:automatic_v3')).toBe('Rules v5 · Automatic v3');
    expect(formatScoringVersion(null)).toBe('Standard scoring');
  });
});
