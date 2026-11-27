import { describe, expect, it } from 'vitest';
import { getStatusLabel, isDurationFacts } from '../../src/lib/evaluation';

describe('getStatusLabel and isDurationFacts', () => {
  it('formats supported state with plain-text neutral styling and points', () => {
    const res100 = getStatusLabel('supported', 100);
    expect(res100.label).toBe('Supported (100 pts)');
    expect(res100.textClass).toBe('text-foreground font-medium');

    const resNull = getStatusLabel('supported', null);
    expect(resNull.label).toBe('Supported (100 pts)');
    expect(resNull.textClass).toBe('text-foreground font-medium');
  });

  it('formats partially_supported state with points', () => {
    const res = getStatusLabel('partially_supported', 50);
    expect(res.label).toBe('Partially Supported (50 pts)');
    expect(res.textClass).toBe('text-foreground');

    const resNull = getStatusLabel('partially_supported', null);
    expect(resNull.label).toBe('Partially Supported (50 pts)');
  });

  it('formats contradicted state', () => {
    const res = getStatusLabel('contradicted', 0);
    expect(res.label).toBe('Contradicted (0 pts)');
    expect(res.textClass).toBe('text-danger font-medium');
  });

  it('formats needs_review state', () => {
    const res = getStatusLabel('needs_review', null);
    expect(res.label).toBe('Needs Review (—)');
    expect(res.textClass).toBe('text-foreground font-semibold');
  });

  it('formats conflicting_evidence state', () => {
    const res = getStatusLabel('conflicting_evidence', null);
    expect(res.label).toBe('Conflicting Evidence (—)');
    expect(res.textClass).toBe('text-foreground font-semibold');
  });

  it('formats not_demonstrated or unrecognized state', () => {
    const res = getStatusLabel('not_demonstrated', null);
    expect(res.label).toBe('Not Demonstrated (—)');
    expect(res.textClass).toBe('text-secondary');

    const resUnknown = getStatusLabel('unknown', null);
    expect(resUnknown.label).toBe('Not Demonstrated (—)');
    expect(resUnknown.textClass).toBe('text-secondary');
  });

  it('identifies duration facts correctly', () => {
    expect(isDurationFacts({ confirmed_months: 12 })).toBe(true);
    expect(isDurationFacts({ confirmed_months: 0 })).toBe(true);
    expect(isDurationFacts({})).toBe(false);
    expect(isDurationFacts(null)).toBe(false);
    expect(isDurationFacts(undefined)).toBe(false);
    expect(isDurationFacts('months')).toBe(false);
    expect(isDurationFacts(12)).toBe(false);
  });
});

describe('active criteria weight total logic (ISSUE-030)', () => {
  function computeActiveTotal(rows: { priority: string; weight: number }[]) {
    return rows
      .filter((r) => r.priority !== 'optional' || r.weight > 0)
      .reduce((sum, r) => sum + r.weight, 0);
  }

  it('includes mandatory and preferred criteria in active total', () => {
    const rows = [
      { priority: 'mandatory', weight: 60 },
      { priority: 'preferred', weight: 40 },
    ];
    expect(computeActiveTotal(rows)).toBe(100);
  });

  it('excludes optional criteria with weight 0', () => {
    const rows = [
      { priority: 'mandatory', weight: 100 },
      { priority: 'optional', weight: 0 },
    ];
    expect(computeActiveTotal(rows)).toBe(100);
  });

  it('includes optional criteria if weight > 0 (aligning with backend active definition)', () => {
    const rows = [
      { priority: 'mandatory', weight: 80 },
      { priority: 'optional', weight: 20 },
    ];
    expect(computeActiveTotal(rows)).toBe(100);
  });

  it('treats mandatory with weight 0 as active (filtered into active sum as 0)', () => {
    const rows = [
      { priority: 'mandatory', weight: 0 },
      { priority: 'mandatory', weight: 100 },
    ];
    expect(computeActiveTotal(rows)).toBe(100);
  });
});
