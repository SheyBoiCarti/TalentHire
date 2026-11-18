import { describe, expect, it } from 'vitest';
import {
  rankCurrent,
  sameCompatibility,
  type CompatibilityKey,
  type Evaluation,
} from '../../src/lib/evaluation';

const defaultKey: CompatibilityKey = {
  vacancy_id: '11111111-1111-1111-1111-111111111111',
  criteria_version_id: '22222222-2222-2222-2222-222222222222',
  embedding_generation_id: '33333333-3333-3333-3333-333333333333',
  rule_version: 'rules_v1',
  scoring_version: 'scoring_v1',
};

function evaluation(overrides: {
  date?: string;
  key?: Partial<CompatibilityKey>;
  current?: boolean;
  applicationId?: string;
  demonstratedMatch?: string | null;
  assessedMatch?: string | null;
  coverage?: number;
}): Evaluation {
  return {
    id: '44444444-4444-4444-4444-444444444444',
    application_id: overrides.applicationId ?? '55555555-5555-5555-5555-555555555555',
    profile_version_id: '66666666-6666-6666-6666-666666666666',
    criteria_version_id: overrides.key?.criteria_version_id ?? defaultKey.criteria_version_id,
    embedding_generation_id: overrides.key?.embedding_generation_id ?? defaultKey.embedding_generation_id,
    fingerprint: 'fixed-fp',
    compatibility_key: { ...defaultKey, ...overrides.key },
    as_of_date: overrides.date ?? '2026-01-01',
    current: overrides.current ?? true,
    results: {},
    metrics: {
      assessed_match: overrides.assessedMatch ?? null,
      demonstrated_match: overrides.demonstratedMatch ?? null,
      coverage: overrides.coverage ?? 0,
      mandatory_unresolved: false,
      coverage_review: false,
    },
    created_at: '2026-01-01T00:00:00Z',
  };
}

describe('evaluation comparator', () => {
  it('date is displayed but does not divide comparable results', () => {
    const a = evaluation({ date: '2026-01-01' });
    const b = evaluation({ date: '2026-02-01' });
    expect(sameCompatibility(a, b)).toBe(true);
    expect(sameCompatibility(a, { ...b, current: false })).toBe(false);
    expect(
      sameCompatibility(a, {
        ...b,
        compatibility_key: {
          ...b.compatibility_key,
          rule_version: 'rules_v2',
        },
      })
    ).toBe(false);
  });

  it('checks all five compatibility key fields', () => {
    const base = evaluation({});
    expect(
      sameCompatibility(base, {
        ...base,
        compatibility_key: { ...base.compatibility_key, vacancy_id: '99999999-9999-9999-9999-999999999999' },
      })
    ).toBe(false);
    expect(
      sameCompatibility(base, {
        ...base,
        compatibility_key: { ...base.compatibility_key, criteria_version_id: '99999999-9999-9999-9999-999999999999' },
      })
    ).toBe(false);
    expect(
      sameCompatibility(base, {
        ...base,
        compatibility_key: { ...base.compatibility_key, embedding_generation_id: '99999999-9999-9999-9999-999999999999' },
      })
    ).toBe(false);
    expect(
      sameCompatibility(base, {
        ...base,
        compatibility_key: { ...base.compatibility_key, rule_version: 'other_rule' },
      })
    ).toBe(false);
    expect(
      sameCompatibility(base, {
        ...base,
        compatibility_key: { ...base.compatibility_key, scoring_version: 'other_scoring' },
      })
    ).toBe(false);
  });
});

describe('rankCurrent', () => {
  it('ranks current rows by demonstrated match descending with UUID tie-breaker', () => {
    const rowA = {
      id: 'app-02',
      current_evaluation: evaluation({ applicationId: 'app-02', demonstratedMatch: '75.00' }),
    };
    const rowB = {
      id: 'app-01',
      current_evaluation: evaluation({ applicationId: 'app-01', demonstratedMatch: '90.50' }),
    };
    const rowC = {
      id: 'app-03',
      current_evaluation: evaluation({ applicationId: 'app-03', demonstratedMatch: '75.00' }),
    };

    const ranked = rankCurrent([rowA, rowB, rowC], defaultKey);
    expect(ranked.map((r) => r.id)).toEqual(['app-01', 'app-02', 'app-03']);
  });

  it('places null demonstrated match last', () => {
    const rowWithScore = {
      id: 'app-score',
      current_evaluation: evaluation({ applicationId: 'app-score', demonstratedMatch: '50.00' }),
    };
    const rowNull = {
      id: 'app-null',
      current_evaluation: evaluation({ applicationId: 'app-null', demonstratedMatch: null }),
    };

    const ranked = rankCurrent([rowNull, rowWithScore], defaultKey);
    expect(ranked.map((r) => r.id)).toEqual(['app-score', 'app-null']);
  });

  it('excludes non-current and incompatible rows from ranking', () => {
    const valid = {
      id: 'app-valid',
      current_evaluation: evaluation({ applicationId: 'app-valid', demonstratedMatch: '80.00' }),
    };
    const stale = {
      id: 'app-stale',
      current_evaluation: evaluation({
        applicationId: 'app-stale',
        current: false,
        demonstratedMatch: '100.00',
      }),
    };
    const incompatible = {
      id: 'app-incompatible',
      current_evaluation: evaluation({
        applicationId: 'app-incompatible',
        key: { rule_version: 'diff' },
        demonstratedMatch: '95.00',
      }),
    };
    const noEval = {
      id: 'app-no-eval',
      current_evaluation: null,
    };

    const ranked = rankCurrent([stale, valid, incompatible, noEval], defaultKey);
    expect(ranked.map((r) => r.id)).toEqual(['app-valid']);
  });

  it('works directly on EvaluationRead arrays', () => {
    const ev1 = evaluation({ applicationId: 'a-uuid', demonstratedMatch: '40.00' });
    const ev2 = evaluation({ applicationId: 'b-uuid', demonstratedMatch: '85.00' });

    const ranked = rankCurrent([ev1, ev2], defaultKey);
    expect(ranked.map((e) => e.application_id)).toEqual(['b-uuid', 'a-uuid']);
  });

  it('ranks mixed-day same-key results together', () => {
    const rowDay1 = {
      id: 'app-day1',
      current_evaluation: evaluation({
        date: '2026-01-01',
        applicationId: 'app-day1',
        demonstratedMatch: '60.00',
      }),
    };
    const rowDay2 = {
      id: 'app-day2',
      current_evaluation: evaluation({
        date: '2026-02-15',
        applicationId: 'app-day2',
        demonstratedMatch: '95.00',
      }),
    };

    const ranked = rankCurrent([rowDay1, rowDay2], defaultKey);
    expect(ranked.map((r) => r.id)).toEqual(['app-day2', 'app-day1']);
  });

  it('bounds demonstrated match numeric conversion between 0 and 100', () => {
    const rowOver = {
      id: 'app-over',
      current_evaluation: evaluation({ applicationId: 'app-over', demonstratedMatch: '125.00' }),
    };
    const row100 = {
      id: 'app-100',
      current_evaluation: evaluation({ applicationId: 'app-100', demonstratedMatch: '100.00' }),
    };
    const rowUnder = {
      id: 'app-under',
      current_evaluation: evaluation({ applicationId: 'app-under', demonstratedMatch: '-15.00' }),
    };
    const rowZero = {
      id: 'app-zero',
      current_evaluation: evaluation({ applicationId: 'app-zero', demonstratedMatch: '0.00' }),
    };

    // 'app-100' and 'app-over' both clamp to 100 -> tie break by UUID ('app-100' < 'app-over')
    // 'app-under' and 'app-zero' both clamp to 0 -> tie break by UUID ('app-under' < 'app-zero')
    const ranked = rankCurrent([rowOver, row100, rowUnder, rowZero], defaultKey);
    expect(ranked.map((r) => r.id)).toEqual(['app-100', 'app-over', 'app-under', 'app-zero']);
  });

  it('infers key from first current row when selectedKey is omitted', () => {
    const rowA = {
      id: 'app-a',
      current_evaluation: evaluation({ applicationId: 'app-a', demonstratedMatch: '70.00' }),
    };
    const rowB = {
      id: 'app-b',
      current_evaluation: evaluation({
        applicationId: 'app-b',
        key: { rule_version: 'rules_v2' },
        demonstratedMatch: '90.00',
      }),
    };
    const rowC = {
      id: 'app-c',
      current_evaluation: evaluation({ applicationId: 'app-c', demonstratedMatch: '80.00' }),
    };

    // Without selectedKey, key is inferred from rowA (rules_v1), excluding rowB (rules_v2)
    const ranked = rankCurrent([rowA, rowB, rowC]);
    expect(ranked.map((r) => r.id)).toEqual(['app-c', 'app-a']);
  });
});
