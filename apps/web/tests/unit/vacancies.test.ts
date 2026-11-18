import { describe, expect, it } from 'vitest';
import { fromProposal, monthsFromYears } from '../../src/components/criteria-editor';

describe('monthsFromYears', () => {
  it('converts valid decimal and integer year strings to whole months', () => {
    expect(monthsFromYears('1')).toBe(12);
    expect(monthsFromYears('2.5')).toBe(30);
    expect(monthsFromYears('0.25')).toBe(3);
    expect(monthsFromYears('0')).toBe(0);
    expect(monthsFromYears('  2.5  ')).toBe(30);
  });

  it('rejects invalid fractional month conversions where months are not integral', () => {
    expect(monthsFromYears('2.3')).toBeNull();
    expect(monthsFromYears('0.1')).toBeNull();
    expect(monthsFromYears('1.33')).toBeNull();
  });

  it('rejects empty, negative, and invalid string inputs', () => {
    expect(monthsFromYears('')).toBeNull();
    expect(monthsFromYears('   ')).toBeNull();
    expect(monthsFromYears('-1')).toBeNull();
    expect(monthsFromYears('-2.5')).toBeNull();
    expect(monthsFromYears('abc')).toBeNull();
    expect(monthsFromYears('1.2.3')).toBeNull();
  });
});

describe('fromProposal', () => {
  it('converts proposed criteria into editable row structures preserving flags', () => {
    const row = fromProposal({
      name: 'SQL Querying',
      evaluation_strategy: 'skill_presence',
      evaluation_config: { skill: 'SQL' },
      source: { block_id: 'description:0', start: 0, end: 3, excerpt: 'SQL' },
      clarifications: ['unspecified experience scope'],
      priority: null,
      weight: null,
    }, 0);

    expect(row.name).toBe('SQL Querying');
    expect(row.strategy).toBe('skill_presence');
    expect(row.config.skill).toBe('SQL');
    expect(row.priority).toBe('mandatory');
    expect(row.weight).toBe(100);
    expect(row.clarifications).toEqual(['unspecified experience scope']);
  });

  it('maps duration configurations correctly', () => {
    const row = fromProposal({
      name: 'Total Experience',
      evaluation_strategy: 'total_work_experience',
      evaluation_config: {
        minimum_months: 60,
        accepted_work_types: ['full_time', 'contract'],
        duration_policy_version: 'calendar_month_union_v1',
      },
      source: { block_id: 'description:0', start: 0, end: 7, excerpt: '5 years' },
      clarifications: [],
    }, 1);

    expect(row.strategy).toBe('total_work_experience');
    expect(row.config.minimum_months).toBe(60);
    expect(row.config.accepted_work_types).toEqual(['full_time', 'contract']);
    expect(row.weight).toBe(0);
  });
});
