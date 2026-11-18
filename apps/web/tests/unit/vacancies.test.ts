import { describe, expect, it } from 'vitest';
import { monthsFromYears } from '../../src/components/criteria-editor';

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
