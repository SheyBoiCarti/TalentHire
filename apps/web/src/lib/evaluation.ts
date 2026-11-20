import type { components } from '@api-types';
import { badgeTokens } from './colors';

export type Evaluation = components['schemas']['EvaluationRead'];
export type CompatibilityKey = components['schemas']['CompatibilityKey'];
export type DurationResult = components['schemas']['DurationResult'];

export interface StatusLabelResult {
  label: string;
  badgeClass: string;
}

/**
 * Returns formatted status label and styling badge class for evaluation criteria results.
 * Resolves DUP-006 & ISSUE-043.
 */
export function getStatusLabel(state: string, points: number | null): StatusLabelResult {
  switch (state) {
    case 'supported':
      return {
        label: `Supported (${points ?? 100} pts)`,
        badgeClass: badgeTokens.success,
      };
    case 'partially_supported':
      return {
        label: `Partially Supported (${points ?? 50} pts)`,
        badgeClass: badgeTokens.info,
      };
    case 'contradicted':
      return {
        label: 'Contradicted (0 pts)',
        badgeClass: badgeTokens.error,
      };
    case 'needs_review':
      return {
        label: 'Needs Review (—)',
        badgeClass: badgeTokens.warning,
      };
    case 'conflicting_evidence':
      return {
        label: 'Conflicting Evidence (—)',
        badgeClass: badgeTokens.warningSubtle,
      };
    case 'not_demonstrated':
    default:
      return {
        label: 'Not Demonstrated (—)',
        badgeClass: badgeTokens.neutral,
      };
  }
}

/**
 * Type guard for DurationResult facts.
 * Resolves DUP-006.
 */
export function isDurationFacts(facts: unknown): facts is DurationResult {
  return typeof facts === 'object' && facts !== null && 'confirmed_months' in facts;
}

export interface EvaluationItem {
  id: string;
  application_id?: string;
  current_evaluation?: Evaluation | null;
  compatibility_key?: CompatibilityKey;
  current?: boolean;
  metrics?: components['schemas']['EvaluationMetricsRead'];
}

export function isKeyEqual(a: CompatibilityKey, b: CompatibilityKey): boolean {
  return (
    a.vacancy_id === b.vacancy_id &&
    a.criteria_version_id === b.criteria_version_id &&
    a.embedding_generation_id === b.embedding_generation_id &&
    a.rule_version === b.rule_version &&
    a.scoring_version === b.scoring_version
  );
}

export function sameCompatibility(a: Evaluation, b: Evaluation): boolean {
  const x = a.compatibility_key;
  const y = b.compatibility_key;
  return (
    Boolean(a.current) &&
    Boolean(b.current) &&
    x.vacancy_id === y.vacancy_id &&
    x.criteria_version_id === y.criteria_version_id &&
    x.embedding_generation_id === y.embedding_generation_id &&
    x.rule_version === y.rule_version &&
    x.scoring_version === y.scoring_version
  );
}

function getEvaluation(row: EvaluationItem): Evaluation | null {
  if (row.current_evaluation !== undefined) {
    return row.current_evaluation;
  }
  if (row.compatibility_key !== undefined) {
    return row as Evaluation;
  }
  return null;
}

function getApplicationId(row: EvaluationItem, evaluation: Evaluation | null): string {
  if (row.application_id) {
    return row.application_id;
  }
  if (evaluation?.application_id) {
    return evaluation.application_id;
  }
  return row.id;
}

function parseDemonstratedMatch(ev: Evaluation): number | null {
  const matchVal = ev.metrics?.demonstrated_match;
  if (matchVal == null) {
    return null;
  }
  if (typeof matchVal === 'string' && matchVal.trim() === '') {
    return null;
  }
  const num = Number(matchVal);
  if (Number.isNaN(num)) {
    return null;
  }
  return Math.min(100, Math.max(0, num));
}

export function rankCurrent<T extends EvaluationItem>(
  rows: T[],
  selectedKey?: CompatibilityKey | null
): T[] {
  const key =
    selectedKey ??
    rows
      .map(getEvaluation)
      .find((ev) => Boolean(ev?.current))?.compatibility_key;

  if (!key) {
    return [];
  }

  const eligible = rows.filter((row) => {
    const ev = getEvaluation(row);
    if (!ev || !ev.current) {
      return false;
    }
    return isKeyEqual(ev.compatibility_key, key);
  });

  return [...eligible].sort((rowA, rowB) => {
    const evA = getEvaluation(rowA)!;
    const evB = getEvaluation(rowB)!;
    const valA = parseDemonstratedMatch(evA);
    const valB = parseDemonstratedMatch(evB);
    const idA = getApplicationId(rowA, evA);
    const idB = getApplicationId(rowB, evB);

    if (valA !== null && valB !== null) {
      if (valA !== valB) {
        return valB - valA;
      }
      return idA.localeCompare(idB);
    }
    if (valA !== null && valB === null) {
      return -1;
    }
    if (valA === null && valB !== null) {
      return 1;
    }
    return idA.localeCompare(idB);
  });
}
